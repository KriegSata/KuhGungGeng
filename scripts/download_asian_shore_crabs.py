"""Download a review collection of Asian shore crab photos from iNaturalist.

Requires requests and Pillow (already present in the project's .venv).
Default: 100 photos in C:/Users/User/Documents/new crab picture.
Only CC0, CC BY and CC BY-SA individual photos are accepted. Attribution and
observation grouping are retained; downloads are not approved training labels.
"""
import argparse
from collections import Counter
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import time
from threading import Lock
from urllib.parse import urlsplit, urlunsplit

from PIL import Image, ImageOps
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


TAXON_ID = 48904
SCIENTIFIC_NAME = 'Hemigrapsus sanguineus'
LICENSES = {'cc0', 'cc-by', 'cc-by-sa'}
DEFAULT_OUTPUT = Path('C:/Users/User/Documents/new crab picture')
MAX_BYTES = 20 * 1024 * 1024
SCHEMA = 'shellfie.online-photo.v1'


def photo_url(photo, size='large'):
    """Use a documented size variant, never an arbitrary external URL."""
    if size not in {'large', 'original'}:
        raise ValueError('Size must be large or original')
    if photo.get('license_code') not in LICENSES or photo.get('hidden') or photo.get('flags'):
        return None
    parsed = urlsplit(photo.get('url', ''))
    pattern = rf'/photos/{int(photo["id"])}/(?:square|thumb|small|medium|large|original)\.(?:jpg|jpeg|png)'
    if parsed.scheme != 'https' or parsed.netloc != 'inaturalist-open-data.s3.amazonaws.com' or not re.fullmatch(pattern, parsed.path):
        return None
    path = re.sub(r'/(square|thumb|small|medium|large|original)\.', f'/{size}.', parsed.path)
    return urlunsplit(('https', parsed.netloc, path, '', ''))


def valid_observation(observation):
    taxon = observation.get('taxon') or {}
    return (observation.get('quality_grade') == 'research' and taxon.get('id') == TAXON_ID
            and taxon.get('name') == SCIENTIFIC_NAME and bool(observation.get('user', {}).get('id')))


def image_metadata(content, min_side):
    with Image.open(BytesIO(content)) as image:
        image.verify()
    with Image.open(BytesIO(content)) as image:
        fmt = image.format
        if fmt not in {'JPEG', 'PNG'}:
            raise ValueError('Only JPEG/PNG photographs are supported')
        rgb = ImageOps.exif_transpose(image).convert('RGB')
        rgb.load()
    if min(rgb.size) < min_side:
        raise ValueError(f'Image too small: {rgb.width}x{rgb.height}')
    gray = rgb.convert('L').resize((9, 8), Image.Resampling.LANCZOS)
    dhash = 0
    for y in range(8):
        for x in range(8):
            dhash = (dhash << 1) | int(gray.getpixel((x, y)) < gray.getpixel((x + 1, y)))
    return dict(width=rgb.width, height=rgb.height, format=fmt,
                sha256=hashlib.sha256(content).hexdigest(),
                canonical_rgb_sha256=hashlib.sha256(f'{rgb.width}x{rgb.height}:RGB:'.encode() + rgb.tobytes()).hexdigest(),
                perceptual_hash=f'{dhash:016x}')


def read_existing(output):
    """Verify prior committed downloads before resuming; leave other files alone."""
    manifest = output / 'sources.jsonl'
    if not manifest.exists():
        return []
    records = []
    for line in manifest.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        name = row['file']
        if row.get('schema_version') != SCHEMA or row.get('taxon_id') != TAXON_ID:
            raise ValueError('Existing manifest belongs to a different collection')
        if not re.fullmatch(r'hemigrapsus_sanguineus_inat_\d+_\d+\.(jpg|png)', name):
            raise ValueError('Unsafe filename in existing manifest')
        path = output / name
        if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError(f'Existing download missing or changed: {name}')
        records.append(row)
    if len({r['photo_id'] for r in records}) != len(records):
        raise ValueError('Existing manifest has repeated photo IDs')
    return records


def plan_photos(observations, records, max_per_observation, max_per_observer, size):
    """Prefer a first view from each observation before adding related views."""
    observations = {o['id']: o for o in observations if valid_observation(o)}
    counts = Counter(r['observation_id'] for r in records)
    observers = Counter(r['observer_id'] for r in records)
    used = {r['photo_id'] for r in records}
    planned = []
    for view in range(max_per_observation):
        for observation in observations.values():
            oid, uid = observation['id'], observation['user']['id']
            if counts[oid] > view or observers[uid] >= max_per_observer:
                continue
            for photo in observation.get('photos', []):
                url = photo_url(photo, size)
                if photo['id'] not in used and url:
                    planned.append((observation, photo, url))
                    used.add(photo['id'])
                    counts[oid] += 1
                    observers[uid] += 1
                    break
    return planned


class Client:
    def __init__(self, delay=1.05):
        self.delay = max(1.0, delay)
        self.last_request = 0.0
        self.rate_lock = Lock()
        self.media_lock = Lock()
        self.last_media = 0.0
        self.byte_lock = Lock()
        self.next_bytes_at = 0.0
        self.session = requests.Session()
        self.session.headers['User-Agent'] = 'ShellfiePhotoCollector/1.0 (Asian shore crab review collection)'
        retry = Retry(total=3, backoff_factor=2, status_forcelist=[429, 500, 502, 503, 504],
                      allowed_methods=['GET'], respect_retry_after_header=True)
        self.session.mount('https://', HTTPAdapter(max_retries=retry, pool_connections=16, pool_maxsize=16))

    def get(self, url, **kwargs):
        is_api = urlsplit(url).netloc == 'api.inaturalist.org'
        lock = self.rate_lock if is_api else self.media_lock
        with lock:
            last = self.last_request if is_api else self.last_media
            time.sleep(max(0, (self.delay if is_api else .25) - (time.monotonic() - last)))
            if is_api:
                self.last_request = time.monotonic()
            else:
                self.last_media = time.monotonic()
        response = self.session.get(url, timeout=(15, 45), **kwargs)
        response.raise_for_status()
        return response

    def observations(self, page):
        with self.get('https://api.inaturalist.org/v1/observations', params=dict(
                taxon_id=TAXON_ID, quality_grade='research', photos='true',
                photo_license=','.join(sorted(LICENSES)), per_page=200, page=page,
                order_by='id', order='desc')) as response:
            return response.json()

    def image(self, url):
        with self.get(url, stream=True) as response:
            if not response.headers.get('Content-Type', '').lower().startswith('image/'):
                raise ValueError('Server did not return an image')
            chunks, size = [], 0
            for chunk in response.iter_content(64 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError('Image exceeds 20 MiB limit')
                # Bound aggregate media throughput to 1 MiB/s (<5 GB/hour),
                # separately from the API's one-query-per-second pacing.
                with self.byte_lock:
                    now = time.monotonic()
                    time.sleep(max(0, self.next_bytes_at - now))
                    self.next_bytes_at = max(now, self.next_bytes_at) + len(chunk) / (1024 * 1024)
                chunks.append(chunk)
            return b''.join(chunks)


def download(output=DEFAULT_OUTPUT, limit=100, min_side=256, max_per_observer=5, max_pages=10,
             size='large', workers=4, max_per_observation=1, observation_cache=None):
    if not (1 <= limit <= 2000 and min_side >= 32 and max_per_observer >= 1 and max_pages >= 1
            and 1 <= workers <= 16 and 1 <= max_per_observation <= 10):
        raise ValueError('Limit must be 1-2000; min-side >=32; workers 1-16; views 1-10; other limits positive')
    if size not in {'large', 'original'}:
        raise ValueError('Size must be large or original')
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    records = read_existing(output)
    seen_photos = {r['photo_id'] for r in records}
    seen_hashes = {r['sha256'] for r in records}
    seen_decoded = {r['canonical_rgb_sha256'] for r in records}
    skipped = Counter()
    client = Client()
    pool = ThreadPoolExecutor(max_workers=workers)
    pending = deque()
    total_available, cache_hash = None, None
    try:
        observations = []
        if len(records) < limit:
            if observation_cache is not None:
                cache_bytes = Path(observation_cache).read_bytes()
                cache = json.loads(cache_bytes)
                if cache.get('source') != 'https://api.inaturalist.org/v1/observations':
                    raise ValueError('Cache must identify the iNaturalist observation API')
                observations = cache['observations']
                cache_hash = hashlib.sha256(cache_bytes).hexdigest()
                total_available = len(observations)
            else:
                for page in range(1, max_pages + 1):
                    payload = client.observations(page)
                    total_available = payload['total_results']
                    observations.extend(payload['results'])
                    print(f'Loaded metadata page {page}: {len(observations)} observations', flush=True)
                    if not payload['results'] or page * 200 >= total_available:
                        break
        candidates = iter(plan_photos(observations, records, max_per_observation, max_per_observer, size))

        def fill_queue():
            # At most two worker windows can hold photo bytes in memory.
            window = min(workers * 2, max(0, limit - len(records)))
            while len(pending) < window:
                item = next(candidates, None)
                if item is None:
                    break
                observation, photo, url = item
                pending.append((observation, photo, url, pool.submit(client.image, url)))

        fill_queue()
        while pending and len(records) < limit:
            observation, photo, url, future = pending.popleft()
            try:
                content = future.result()
                metadata = image_metadata(content, min_side)
                if metadata['sha256'] in seen_hashes or metadata['canonical_rgb_sha256'] in seen_decoded:
                    skipped['duplicate'] += 1
                    fill_queue()
                    continue
                observer = observation['user']
                extension = 'jpg' if metadata['format'] == 'JPEG' else 'png'
                filename = f'hemigrapsus_sanguineus_inat_{observation["id"]}_{photo["id"]}.{extension}'
                row = dict(schema_version=SCHEMA, file=filename, **metadata,
                           downloaded_at=datetime.now(timezone.utc).isoformat(),
                           source='iNaturalist', observation_id=observation['id'], photo_id=photo['id'],
                           observation_url=f'https://www.inaturalist.org/observations/{observation["id"]}',
                           photo_page_url=f'https://www.inaturalist.org/photos/{photo["id"]}',
                           download_url=url, media_size=size, license_code=photo['license_code'],
                           attribution=photo.get('attribution'), license_version=None,
                           photographer_name=photo.get('attribution_name'),
                           observer_id=observer['id'], observer_login=observer.get('login'),
                           observer_name=observer.get('name'), observed_on=observation.get('observed_on'),
                           observation_group=f'inaturalist-observation-{observation["id"]}',
                           creator_group=f'inaturalist-observer-{observer["id"]}',
                           quality_grade=observation['quality_grade'], taxon_id=TAXON_ID,
                           scientific_name=SCIENTIFIC_NAME, species_hint='hemigrapsus-sanguineus',
                           species_id=None, verification_status='unreviewed',
                           training_ready=False, approved_for_release=False, split='unassigned')
                with (output / filename).open('xb') as file:
                    file.write(content)
                with (output / 'sources.jsonl').open('a', encoding='utf-8') as file:
                    file.write(json.dumps(row, ensure_ascii=False) + '\n')
            except (requests.RequestException, OSError, ValueError, Image.DecompressionBombError) as error:
                skipped[type(error).__name__] += 1
                with (output / 'download-errors.jsonl').open('a', encoding='utf-8') as file:
                    file.write(json.dumps(dict(observation_id=observation['id'], photo_id=photo['id'], error=str(error))) + '\n')
                print(f'Skipped photo {photo["id"]}: {error}', flush=True)
                fill_queue()
                continue
            records.append(row)
            seen_photos.add(photo['id'])
            seen_hashes.add(metadata['sha256'])
            seen_decoded.add(metadata['canonical_rgb_sha256'])
            print(f'Saved {len(records)}/{limit}: {filename}', flush=True)
            fill_queue()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        client.session.close()
        observation_counts = Counter(r['observation_id'] for r in records)
        observer_counts = Counter(r['observer_id'] for r in records)
        report = dict(species=SCIENTIFIC_NAME, taxon_id=TAXON_ID, output=str(output),
                      requested_total=limit, saved_total=len(records), target_reached=len(records)>=limit,
                      available_observations=total_available, unique_observations=len(observation_counts),
                      unique_observers=len(observer_counts), licenses=dict(Counter(r['license_code'] for r in records)),
                      min_side=min_side, media_size_this_run=size, workers=workers,
                      max_per_observer=max_per_observer, max_per_observation=max_per_observation,
                      maximum_saved_per_observation=max(observation_counts.values(), default=0),
                      maximum_saved_per_observer=max(observer_counts.values(), default=0),
                      observation_cache_sha256=cache_hash, skipped_this_run=dict(skipped),
                      training_ready=False, approved_for_release=False)
        (output / 'download-summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        (output / 'README-download.txt').write_text(
            'Asian shore crab: Hemigrapsus sanguineus, iNaturalist taxon 48904.\n'
            'All photos are in this folder; sources.jsonl contains attribution, licenses, URLs and checksums.\n'
            'Individual photos use CC0, CC BY or CC BY-SA. Keep required attribution/license notices.\n'
            'Image bytes are preserved; license versions are not guessed from API codes. See source pages.\n'
            'Research-grade source labels remain unreviewed Shellfie candidates. No model training occurs.\n'
            'Multiple views of an observation share observation_group and must stay in the same dataset split.\n'
            'Photographer/source groups, near duplicates, species and boxes still need review before training.\n'
            'Rerun to resume to the requested total without overwriting existing image files.\n', encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--limit', type=int, default=100, help='Target total, including previously saved photos (1-2000)')
    parser.add_argument('--min-side', type=int, default=256)
    parser.add_argument('--max-per-observer', type=int, default=5)
    parser.add_argument('--max-per-observation', type=int, default=1, help='Distinct photos per observation (1-10); related views remain grouped')
    parser.add_argument('--observation-cache', type=Path, help='Previously fetched API observation metadata JSON')
    parser.add_argument('--max-pages', type=int, default=10)
    parser.add_argument('--size', choices=['large', 'original'], default='large', help='1024px maximum or original-size variant')
    parser.add_argument('--workers', type=int, default=4, help='Concurrent media transfers, 1-16; starts and aggregate bytes remain rate-limited')
    args = parser.parse_args()
    print(json.dumps(download(args.output, args.limit, args.min_side, args.max_per_observer, args.max_pages,
                              args.size, args.workers, args.max_per_observation, args.observation_cache), indent=2))

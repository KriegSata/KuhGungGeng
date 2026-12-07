"""Inventory source images without assigning labels or altering source files."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageOps


EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tif', '.tiff'}


def image_identity(path):
    with Image.open(path) as image:
        image.verify()
    with Image.open(path) as image:
        fmt = image.format
        rgb = ImageOps.exif_transpose(image).convert('RGB')
        rgb.load()
    gray = rgb.convert('L').resize((9, 8), Image.Resampling.LANCZOS)
    dhash = 0
    for y in range(8):
        for x in range(8):
            dhash = (dhash << 1) | int(gray.getpixel((x, y)) < gray.getpixel((x + 1, y)))
    canonical = hashlib.sha256(f'{rgb.width}x{rgb.height}:RGB:'.encode() + rgb.tobytes()).hexdigest()
    return dict(width=rgb.width, height=rgb.height, format=fmt,
                canonical_rgb_sha256=canonical, perceptual_hash=f'{dhash:016x}')


def historical_index(paths):
    index = defaultdict(list)
    compared = []
    for path in sorted(set(paths)):
        count = 0
        for line, text in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            if not text.strip():
                continue
            row = json.loads(text)
            digest = row.get('sha256')
            if isinstance(digest, str) and len(digest) == 64:
                index[digest.lower()].append(dict(manifest=path.as_posix(), line=line,
                                                 split=row.get('split', 'unspecified')))
                count += 1
        compared.append(dict(path=path.as_posix(), rows_with_source_sha256=count,
                             sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    return index, compared


def near_duplicate_components(hashes):
    """Exact radius-4 Hamming components using five disjoint bands.

    At most four differing bits leave at least one of five bands unchanged.
    Band hits are candidates only; the full 64-bit distance is always checked.
    """
    parents = list(range(len(hashes)))

    def find(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    bands = [defaultdict(list) for _ in range(5)]
    identical = {}
    for i, value in enumerate(hashes):
        if value in identical:
            parents[find(i)] = find(identical[value])
            continue
        signatures = [(value >> offset) & ((1 << width) - 1)
                      for offset, width in ((0, 13), (13, 13), (26, 13), (39, 13), (52, 12))]
        candidates = set()
        for band, signature in zip(bands, signatures):
            candidates.update(band.get(signature, ()))
        for j in candidates:
            if (value ^ hashes[j]).bit_count() <= 4:
                parents[find(i)] = find(j)
        for band, signature in zip(bands, signatures):
            band[signature].append(i)
        identical[value] = i
    groups = defaultdict(list)
    for i in range(len(hashes)):
        groups[find(i)].append(i)
    return list(groups.values())


def identity_index(paths):
    """Reuse decoded identities only after a fresh source-byte hash match."""
    fields = ('width', 'height', 'format', 'canonical_rgb_sha256', 'perceptual_hash')
    cache, manifests = {}, []
    for path in paths:
        used = 0
        for text in path.read_text(encoding='utf-8').splitlines():
            if not text.strip():
                continue
            row = json.loads(text)
            if row.get('validation_status', 'valid') != 'valid' or not row.get('sha256') or not all(k in row for k in fields):
                continue
            identity = {k: row[k] for k in fields}
            if row['sha256'] in cache and cache[row['sha256']] != identity:
                raise ValueError('Conflicting cached identities for the same source bytes')
            cache[row['sha256']] = identity
            used += 1
        manifests.append(dict(path=path.as_posix(), sha256=hashlib.sha256(path.read_bytes()).hexdigest(), usable_rows=used))
    return cache, manifests


def inventory(root, historical=(), identity_manifests=(), progress=None):
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError('Source must be a directory')
    old, compared = historical_index(historical)
    identities, identity_sources = identity_index(identity_manifests)
    cache_hits = 0
    rows, ignored = [], []
    for path in sorted(root.rglob('*')):
        if path.is_dir():
            continue
        relative = path.relative_to(root).as_posix()
        if path.suffix.lower() not in EXTENSIONS:
            ignored.append(relative)
            continue
        # Do not follow a file link out of the source set.
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError(f'Image link is outside the inventory policy: {relative}')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        row = dict(schema_version='shellfie.inventory.v1',
                   asset_id='asset-' + hashlib.sha256(relative.encode('utf-8')).hexdigest()[:20],
                   source=relative, sha256=digest, bytes=path.stat().st_size,
                   species_id=None, crab_presence=None, verification_status='unreviewed',
                   training_rights=None, source_url=None, creator=None, license=None,
                   split='unassigned', historical_matches=old.get(digest, []))
        try:
            identity = identities.get(digest)
            if identity is None:
                identity = image_identity(path)
                identities[digest] = identity
            else:
                cache_hits += 1
            row.update(identity, validation_status='valid', error=None)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            row.update(validation_status='invalid', error=f'{type(error).__name__}: {error}')
        rows.append(row)
        if progress and len(rows) % 250 == 0:
            progress(f'Inventoried {len(rows)} images; reused {cache_hits} byte-matched decoded identities')

    exact, canonical = defaultdict(list), defaultdict(list)
    valid = [row for row in rows if row['validation_status'] == 'valid']
    for row in rows:
        exact[row['sha256']].append(row['asset_id'])
    for row in valid:
        canonical[row['canonical_rgb_sha256']].append(row['asset_id'])
    components = near_duplicate_components([int(row['perceptual_hash'], 16) for row in valid])
    groups = [[valid[i] for i in component] for component in components]
    for group in groups:
        group_id = hashlib.sha256('|'.join(sorted({r['sha256'] for r in group})).encode()).hexdigest()
        for row in group:
            row['near_duplicate_candidate_group'] = group_id
    for row in rows:
        row['exact_duplicate_group'] = row['sha256']
        row['canonical_duplicate_group'] = row.get('canonical_rgb_sha256')
    return rows, dict(schema_version='shellfie.inventory.v1', source_root=str(root),
                      images=len(rows), valid_images=len(valid), invalid_images=len(rows) - len(valid),
                      unique_file_hashes=len(exact), unique_decoded_images=len(canonical),
                      exact_duplicate_groups=[v for v in exact.values() if len(v) > 1],
                      canonical_duplicate_groups=[v for v in canonical.values() if len(v) > 1],
                      near_duplicate_candidate_groups=[[r['asset_id'] for r in g] for g in groups if len(g) > 1],
                      historical_matched_images=sum(bool(r['historical_matches']) for r in rows),
                      historical_manifests=compared, ignored_files=ignored,
                      decoded_identity_cache_hits=cache_hits, identity_cache_manifests=identity_sources,
                      near_duplicate_algorithm='five-band exact Hamming distance <=4 connected components',
                      limitations=['Near-duplicate groups are review candidates, not approved leakage groups',
                                   'Historical comparison covers only source-byte hashes in listed manifests',
                                   'Unavailable original/prepared datasets cannot be compared exhaustively',
                                   'No labels, provenance or rights were inferred; no splits assigned'])


def write_inventory(root, output, historical=(), identity_manifests=(), progress=None):
    # Versioned outputs cannot silently replace prior review evidence.
    if output.exists():
        raise ValueError('Output exists; choose a new versioned directory')
    if output.resolve().is_relative_to(root.resolve()):
        raise ValueError('Output must be outside the source directory')
    rows, report = inventory(root, historical, identity_manifests, progress)
    output.mkdir(parents=True)
    manifest = output / 'inventory.jsonl'
    manifest.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows), encoding='utf-8')
    report['manifest_sha256'] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    (output / 'summary.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--historical', type=Path, action='append', default=[])
    parser.add_argument('--identity-cache', type=Path, action='append', default=[])
    args = parser.parse_args()
    report = write_inventory(args.root, args.output, args.historical, args.identity_cache,
                             lambda message: print(message, flush=True))
    print(json.dumps({k: v for k, v in report.items() if not k.endswith('_groups')}, indent=2))


if __name__ == '__main__':
    main()

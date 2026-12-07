import hashlib
from io import BytesIO
import json

from PIL import Image
import pytest
from types import SimpleNamespace

from scripts import download_asian_shore_crabs as collector
from scripts.download_asian_shore_crabs import image_metadata, photo_url, read_existing, valid_observation


def test_each_photo_license_and_exact_species_are_checked():
    photo = dict(id=12, license_code='cc-by', url='https://inaturalist-open-data.s3.amazonaws.com/photos/12/square.jpg')
    assert photo_url(photo).endswith('/12/large.jpg')
    assert photo_url(photo, 'original').endswith('/12/original.jpg')
    assert photo_url({**photo, 'license_code': 'cc-by-nc'}) is None
    assert photo_url({**photo, 'license_code': None}) is None
    assert photo_url({**photo, 'url': 'https://example.com/photos/12/square.jpg'}) is None
    assert photo_url({**photo, 'hidden': True}) is None
    obs = dict(quality_grade='research', taxon=dict(id=48904, name='Hemigrapsus sanguineus'), user=dict(id=1))
    assert valid_observation(obs)
    assert not valid_observation({**obs, 'taxon': dict(id=1, name='Varuna litterata')})
    assert not valid_observation({**obs, 'quality_grade': 'needs_id'})


def test_decoded_duplicates_are_detectable_without_rewriting_images():
    image = Image.new('RGB', (300, 400), 'blue')
    first, second = BytesIO(), BytesIO()
    image.save(first, format='PNG', compress_level=0)
    image.save(second, format='PNG', compress_level=9)
    a, b = image_metadata(first.getvalue(), 256), image_metadata(second.getvalue(), 256)
    assert a['sha256'] != b['sha256']
    assert a['canonical_rgb_sha256'] == b['canonical_rgb_sha256']
    with pytest.raises(ValueError, match='too small'):
        image_metadata(first.getvalue(), 500)


def test_resume_rejects_changed_or_unsafe_files(tmp_path):
    filename = 'hemigrapsus_sanguineus_inat_1_2.jpg'
    image = tmp_path / filename
    image.write_bytes(b'original')
    row = dict(schema_version='shellfie.online-photo.v1', taxon_id=48904, file=filename,
               sha256=hashlib.sha256(image.read_bytes()).hexdigest(), observation_id=1, photo_id=2)
    manifest = tmp_path / 'sources.jsonl'
    manifest.write_text(json.dumps(row))
    assert len(read_existing(tmp_path)) == 1
    image.write_bytes(b'changed')
    with pytest.raises(ValueError, match='changed'):
        read_existing(tmp_path)
    manifest.write_text(json.dumps({**row, 'file': '../other.jpg'}))
    with pytest.raises(ValueError, match='Unsafe'):
        read_existing(tmp_path)


def test_download_and_resume_preserve_attribution_and_unrelated_files(tmp_path, monkeypatch):
    def photo(number, license='cc-by'):
        return dict(id=number, license_code=license, attribution=f'Photographer {number}',
                    url=f'https://inaturalist-open-data.s3.amazonaws.com/photos/{number}/square.jpg')

    class FakeClient:
        calls = 0

        def __init__(self):
            self.session = SimpleNamespace(close=lambda: None)

        def observations(self, page):
            FakeClient.calls += 1
            return dict(total_results=2, results=[
                dict(id=1, taxon=dict(id=48904, name='Hemigrapsus sanguineus'), quality_grade='research',
                     user=dict(id=1, login='one'), photos=[photo(10, 'cc-by-nc'), photo(11), photo(13)]),
                dict(id=2, taxon=dict(id=48904, name='Hemigrapsus sanguineus'), quality_grade='research',
                     user=dict(id=2, login='two'), photos=[photo(12, 'cc-by-sa'), photo(14)])])

        def image(self, url):
            buffer = BytesIO()
            pid = int(url.split('/')[-2])
            Image.new('RGB', (300, 400), (pid * 10, pid, 50)).save(buffer, format='JPEG')
            return buffer.getvalue()

    monkeypatch.setattr(collector, 'Client', FakeClient)
    unrelated = tmp_path / 'my-existing-photo.jpg'
    unrelated.write_bytes(b'untouched')
    summary = collector.download(tmp_path, limit=2, workers=2)
    assert summary['saved_total'] == 2 and summary['target_reached']
    records = read_existing(tmp_path)
    assert [r['photo_id'] for r in records] == [11, 12]
    assert all(r['attribution'] and r['species_id'] is None and r['split'] == 'unassigned' for r in records)
    before = (tmp_path / 'sources.jsonl').read_bytes()
    collector.download(tmp_path, limit=2, workers=2)
    assert FakeClient.calls == 1  # A completed collection resumes without network work.
    assert (tmp_path / 'sources.jsonl').read_bytes() == before
    assert unrelated.read_bytes() == b'untouched'
    expanded = collector.download(tmp_path, limit=4, workers=2, max_per_observation=2)
    assert expanded['saved_total'] == 4 and expanded['unique_observations'] == 2
    resumed = read_existing(tmp_path)
    assert len({r['photo_id'] for r in resumed}) == 4
    for oid in (1, 2):
        assert len({r['observation_group'] for r in resumed if r['observation_id'] == oid}) == 1
    assert (tmp_path / 'sources.jsonl').read_bytes().startswith(before)


def test_multiview_planning_preserves_groups_caps_and_resume():
    def observation(oid, uid, photo_ids):
        return dict(id=oid, taxon=dict(id=48904, name='Hemigrapsus sanguineus'), quality_grade='research',
                    user=dict(id=uid), photos=[dict(id=pid, license_code='cc-by',
                    url=f'https://inaturalist-open-data.s3.amazonaws.com/photos/{pid}/square.jpg') for pid in photo_ids])
    observations = [observation(1, 10, [11, 12, 13]), observation(2, 20, [21, 22, 23]),
                    observation(3, 10, [31, 32, 33])]
    existing = [dict(photo_id=11, observation_id=1, observer_id=10)]
    planned = collector.plan_photos(observations, existing, 2, 3, 'large')
    assert [o['id'] for o, _, _ in planned[:2]] == [2, 3]  # Cover new observations before extra views.
    assert 11 not in [p['id'] for _, p, _ in planned]
    from collections import Counter
    per_observation = Counter([1] + [o['id'] for o, _, _ in planned])
    per_observer = Counter([10] + [o['user']['id'] for o, _, _ in planned])
    assert max(per_observation.values()) <= 2 and max(per_observer.values()) <= 3

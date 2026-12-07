import hashlib
import json
import shutil

from PIL import Image
import pytest

from ml.inventory_photos import inventory, write_inventory, near_duplicate_components


def test_inventory_preserves_sources_and_marks_unreviewed_duplicates(tmp_path):
    root = tmp_path / 'photos'
    root.mkdir()
    Image.new('RGB', (32, 24), 'red').save(root / 'a.jpg')
    shutil.copyfile(root / 'a.jpg', root / 'copy.jpg')
    (root / 'bad.jpg').write_bytes(b'not an image')
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    historical = tmp_path / 'old.jsonl'
    historical.write_text(json.dumps(dict(sha256=hashlib.sha256(before['a.jpg']).hexdigest(), split='test')))
    rows, report = inventory(root, [historical])
    assert report['images'] == 3
    assert report['valid_images'] == 2
    assert report['unique_file_hashes'] == 2
    assert report['historical_matched_images'] == 2
    assert len(report['exact_duplicate_groups']) == 1
    assert all(r['species_id'] is None and r['split'] == 'unassigned' for r in rows)
    assert all(r['training_rights'] is None and r['verification_status'] == 'unreviewed' for r in rows)
    assert {p.name: p.read_bytes() for p in root.iterdir()} == before
    output = tmp_path / 'v1'
    write_inventory(root, output, [historical])
    with pytest.raises(ValueError, match='exists'):
        write_inventory(root, output)


def test_canonical_duplicates_and_exif_orientation(tmp_path):
    root = tmp_path / 'photos'
    root.mkdir()
    image = Image.new('RGB', (20, 10), 'blue')
    exif = Image.Exif()
    exif[274] = 6
    image.save(root / 'rotated.jpg', exif=exif)
    rows, _ = inventory(root)
    assert (rows[0]['width'], rows[0]['height']) == (10, 20)
    image.save(root / 'a.png', compress_level=0)
    image.save(root / 'b.png', compress_level=9)
    _, report = inventory(root)
    assert len(report['canonical_duplicate_groups']) == 1
    assert report['unique_file_hashes'] == 3


def test_indexed_hamming_groups_match_bruteforce_with_transitive_edges():
    import random
    rng = random.Random(42)
    values = [rng.getrandbits(64) for _ in range(250)]
    # Four differing bands and a transitive edge across a distance of eight.
    a = values[0]
    b = a ^ sum(1 << bit for bit in (0, 13, 26, 39))
    c = b ^ sum(1 << bit for bit in (1, 14, 27, 52))
    values.extend([a, b, c, 0, 0, 0, (1 << 64) - 1])
    parents = list(range(len(values)))

    def root(i):
        while parents[i] != i:
            i = parents[i]
        return i

    for i, value in enumerate(values):
        for j in range(i):
            if (value ^ values[j]).bit_count() <= 4:
                parents[root(i)] = root(j)
    expected = {}
    for i in range(len(values)):
        expected.setdefault(root(i), set()).add(i)
    assert {frozenset(g) for g in near_duplicate_components(values)} == {frozenset(g) for g in expected.values()}


def test_identity_cache_requires_exact_source_bytes_and_never_promotes_review(tmp_path, monkeypatch):
    root = tmp_path / 'source'
    root.mkdir()
    Image.new('RGB', (40, 32), 'red').save(root / 'one.png')
    initial, _ = inventory(root)
    initial[0].update(species_id='trusted-looking-label', training_rights=True, verification_status='expert_reviewed')
    cache = tmp_path / 'cache.jsonl'
    cache.write_text(json.dumps(initial[0]))
    from ml import inventory_photos
    original_decode = inventory_photos.image_identity
    monkeypatch.setattr(inventory_photos, 'image_identity', lambda _: pytest.fail('Unnecessary decode'))
    rows, report = inventory(root, identity_manifests=[cache])
    assert report['decoded_identity_cache_hits'] == 1
    assert rows[0]['species_id'] is None and rows[0]['training_rights'] is None
    assert rows[0]['verification_status'] == 'unreviewed'
    monkeypatch.setattr(inventory_photos, 'image_identity', original_decode)
    Image.new('RGB', (41, 32), 'blue').save(root / 'one.png')
    rows, report = inventory(root, identity_manifests=[cache])
    assert report['decoded_identity_cache_hits'] == 0 and rows[0]['width'] == 41

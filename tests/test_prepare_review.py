import hashlib
import json
import shutil
import zipfile

from PIL import Image
import pytest

from ml.inventory_photos import write_inventory
from ml.prepare_review import stage


def test_packet_deduplicates_and_never_approves_drafts(tmp_path):
    root = tmp_path / 'photos'
    root.mkdir()
    Image.new('RGB', (40, 20), 'green').save(root / 'a.jpg')
    shutil.copyfile(root / 'a.jpg', root / 'copy.jpg')
    inventory = tmp_path / 'inventory'
    write_inventory(root, inventory)
    packet = tmp_path / 'packet'
    report = stage(inventory, packet, proposer=lambda image: [([-1, 2, 30, 18], .7)])
    assert report['task_images'] == 1 and report['draft_boxes'] == 1
    assert report['reviewed_images'] == 0 and report['training_ready'] is False
    coco = json.loads((packet / 'draft-coco.json').read_text())
    assert coco['annotations'][0]['bbox'] == [0, 2, 30, 16]
    assert coco['annotations'][0]['attributes']['species_review_status'] == 'unreviewed'
    mapping = json.loads((packet / 'image-mapping.jsonl').read_text())
    assert len(mapping['aliases']) == 2
    labels = json.loads((packet / 'cvat-labels.json').read_text())
    status = next(a for a in labels[0]['attributes'] if a['name'] == 'species_review_status')
    assert 'user_reviewed' in status['values'] and status['default_value'] == 'unreviewed'
    with zipfile.ZipFile(packet / 'images.zip') as archive:
        assert archive.namelist() == [mapping['file_name']]
    with pytest.raises(ValueError, match='exists'):
        stage(inventory, packet)


def test_changed_sources_and_inventory_fail_before_staging(tmp_path):
    root = tmp_path / 'photos'
    root.mkdir()
    image = root / 'a.jpg'
    Image.new('RGB', (40, 20), 'green').save(image)
    inventory = tmp_path / 'inventory'
    write_inventory(root, inventory)
    before = hashlib.sha256(image.read_bytes()).hexdigest()
    Image.new('RGB', (40, 20), 'blue').save(image)
    assert hashlib.sha256(image.read_bytes()).hexdigest() != before
    with pytest.raises(ValueError, match='Source checksum'):
        stage(inventory, tmp_path / 'packet')
    assert not (tmp_path / 'packet').exists()
    (inventory / 'inventory.jsonl').write_text('{}')
    with pytest.raises(ValueError, match='Inventory checksum'):
        stage(inventory, tmp_path / 'packet')

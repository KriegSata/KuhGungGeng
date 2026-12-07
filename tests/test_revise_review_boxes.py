import hashlib
import json

from PIL import Image
import pytest

from ml.inventory_photos import write_inventory
from ml.prepare_review import stage
from ml.revise_review_boxes import revise, revise_partial


def setup_revision(tmp_path, duplicate=True):
    root = tmp_path / 'photos'
    root.mkdir()
    Image.new('RGB', (40, 20), 'green').save(root / 'a.jpg')
    inventory = tmp_path / 'inventory'
    write_inventory(root, inventory)
    packet = tmp_path / 'packet'
    stage(inventory, packet, proposer=lambda image: [([1, 2, 30, 18], .7), ([4, 3, 32, 18], .6)] if duplicate else [])
    row = json.loads((packet / 'image-mapping.jsonl').read_text())
    coco_path = packet / 'draft-coco.json'
    coco = json.loads(coco_path.read_text())
    coco['images'][0]['observation_group'] = 'session-1'
    coco_path.write_text(json.dumps(coco))
    corrections = tmp_path / 'patch.json'
    corrections.write_text(json.dumps({'corrections': [dict(number=5, asset_id=row['asset_id'],
        prepared_sha256=row['prepared_sha256'], species_id='portunus-pelagicus', bbox_xyxy=[.1, .05, .95, .95])]}))
    return packet, coco_path, corrections


def test_revision_merges_duplicate_preserves_labels_groups_and_original(tmp_path):
    packet, annotations, patches = setup_revision(tmp_path)
    original = annotations.read_bytes()
    output = tmp_path / 'v1'
    report = revise(packet, annotations, patches, output)
    coco = json.loads((output / 'annotations.json').read_text())
    assert report['actions'] == {'replace_duplicate': 1}
    assert len(coco['annotations']) == 1
    assert coco['annotations'][0]['bbox'] == [4, 1, 34, 18]
    assert coco['annotations'][0]['attributes']['replaces_annotation_ids'] == [1, 2]
    assert coco['annotations'][0]['attributes']['box_review_status'] == 'pending'
    assert coco['images'][0]['observation_group'] == 'session-1'
    assert coco['annotations'][0]['attributes']['species_id'] == 'portunus-pelagicus'
    assert report['training_ready'] is False
    assert annotations.read_bytes() == original
    with pytest.raises(ValueError, match='exists'):
        revise(packet, annotations, patches, output)


def test_missing_box_is_draft_and_bad_coordinates_fail(tmp_path):
    packet, annotations, patches = setup_revision(tmp_path, duplicate=False)
    report = revise(packet, annotations, patches, tmp_path / 'v1')
    assert report['actions'] == {'add_missing': 1}
    data = json.loads(patches.read_text())
    data['corrections'][0]['bbox_xyxy'][2] = float('nan')
    patches.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='Invalid normalized'):
        revise(packet, annotations, patches, tmp_path / 'v2')
    assert not (tmp_path / 'v2').exists()


def test_changed_prepared_image_cannot_use_stale_box_reference(tmp_path):
    packet, annotations, patches = setup_revision(tmp_path)
    image = next((packet / 'images').glob('*.png'))
    image.write_bytes(b'changed')
    with pytest.raises(ValueError, match='checksum'):
        revise(packet, annotations, patches, tmp_path / 'v1')


def setup_partial_revision(tmp_path):
    root = tmp_path / 'photos'
    root.mkdir()
    Image.new('RGB', (40, 20), 'green').save(root / 'a.jpg')
    Image.new('RGB', (40, 20), 'red').save(root / 'b.jpg')
    inventory, packet = tmp_path / 'inventory', tmp_path / 'packet'
    write_inventory(root, inventory)
    stage(inventory, packet, proposer=lambda image: [([1, 2, 30, 18], .7)])
    rows = [json.loads(s) for s in (packet / 'image-mapping.jsonl').read_text().splitlines()]
    source = packet / 'draft-coco.json'
    document = dict(event_id='test-feedback', source_annotations_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                    corrections=[dict(number=1, asset_id=rows[0]['asset_id'], prepared_sha256=rows[0]['prepared_sha256'],
                                      boxes_xyxy=[[.1, .1, .4, .9], [.6, .1, .9, .9]])])
    patches = tmp_path / 'patch.json'
    patches.write_text(json.dumps(document))
    return packet, source, patches, rows


def test_partial_multi_crab_revision_preserves_unknown_labels_and_untouched_objects(tmp_path):
    packet, source, patches, rows = setup_partial_revision(tmp_path)
    original = source.read_bytes()
    old = json.loads(original)
    target_id = next(i['id'] for i in old['images'] if i['file_name'] == rows[0]['file_name'])
    untouched = [a for a in old['annotations'] if a['image_id'] != target_id]
    report = revise_partial(packet, source, patches, tmp_path / 'revision')
    result = json.loads((tmp_path / 'revision' / 'annotations.json').read_text())
    assert [a for a in result['annotations'] if a['image_id'] != target_id] == untouched
    changed = [a for a in result['annotations'] if a['image_id'] == target_id]
    assert len(changed) == 2
    assert all(a['attributes']['species_id'] == 'unknown' and
               a['attributes']['box_review_status'] == 'pending' and
               not a['attributes'].get('user_species_confirmed') for a in changed)
    assert len({a['id'] for a in result['annotations']}) == 3
    assert report['changed_images'] == 1 and report['human_box_reviews'] == 0
    assert not report['training_ready']
    assert source.read_bytes() == original


@pytest.mark.parametrize('fault', ['source', 'image', 'empty', 'number'])
def test_partial_revision_rejects_stale_references_and_implicit_negatives(tmp_path, fault):
    packet, source, patches, rows = setup_partial_revision(tmp_path)
    document = json.loads(patches.read_text())
    if fault == 'source':
        source.write_text(source.read_text() + ' ')
    elif fault == 'image':
        (packet / 'images' / rows[0]['file_name']).write_bytes(b'changed')
    elif fault == 'empty':
        document['corrections'][0]['boxes_xyxy'] = []
    else:
        document['corrections'][0]['number'] = 2
    patches.write_text(json.dumps(document))
    with pytest.raises(ValueError):
        revise_partial(packet, source, patches, tmp_path / 'revision')
    assert not (tmp_path / 'revision').exists()

import csv
import json

from PIL import Image
import pytest

from ml.import_review import collect
from ml.inventory_photos import write_inventory
from ml.prepare_review import stage


def make_packet(tmp_path):
    photos = tmp_path / 'photos'
    photos.mkdir()
    Image.new('RGB', (40, 20), 'green').save(photos / 'a.jpg')
    inventory = tmp_path / 'inventory'
    write_inventory(photos, inventory)
    packet = tmp_path / 'packet'
    stage(inventory, packet, proposer=lambda image: [([0, 2, 30, 18], .7)])
    return packet


def complete_csv(packet, presence='true'):
    path = packet / 'review.csv'
    with path.open(newline='') as file:
        reader = csv.DictReader(file)
        fields, rows = reader.fieldnames, list(reader)
    for row in rows:
        row.update(review_status='reviewed', reviewer='Test reviewer', crab_presence=presence)
    with path.open('w', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_drafts_cannot_be_imported_as_reviewed_data(tmp_path):
    packet = make_packet(tmp_path)
    with pytest.raises(ValueError, match='explicit completed review'):
        collect(packet, packet / 'draft-coco.json', packet / 'review.csv', tmp_path / 'reviewed')
    assert not (tmp_path / 'reviewed').exists()


def test_reviewed_boxes_stay_unknown_without_expert_species_and_rights(tmp_path):
    packet = make_packet(tmp_path)
    complete_csv(packet)
    output = tmp_path / 'reviewed'
    report = collect(packet, packet / 'draft-coco.json', packet / 'review.csv', output)
    record = json.loads((output / 'reviewed.jsonl').read_text())
    assert record['objects'][0]['bbox_xyxy'] == [0, .1, .75, .9]
    assert record['objects'][0]['species_id'] is None
    assert record['training_rights'] is None
    assert record['split'] == 'unassigned'
    assert report['training_ready'] is False
    with pytest.raises(ValueError, match='exists'):
        collect(packet, packet / 'draft-coco.json', packet / 'review.csv', output)


def test_negative_requires_explicit_review_and_no_boxes(tmp_path):
    packet = make_packet(tmp_path)
    complete_csv(packet, presence='false')
    with pytest.raises(ValueError, match='conflicts'):
        collect(packet, packet / 'draft-coco.json', packet / 'review.csv', tmp_path / 'reviewed')
    coco = json.loads((packet / 'draft-coco.json').read_text())
    coco['annotations'] = []
    path = packet / 'negative.json'
    path.write_text(json.dumps(coco))
    collect(packet, path, packet / 'review.csv', tmp_path / 'reviewed')
    record = json.loads((tmp_path / 'reviewed/reviewed.jsonl').read_text())
    assert record['crab_presence'] is False and record['objects'] == []


def test_import_preserves_session_and_rejects_conflicting_group(tmp_path):
    packet = make_packet(tmp_path)
    complete_csv(packet)
    coco_path = packet / 'draft-coco.json'
    coco = json.loads(coco_path.read_text())
    coco['images'][0].update(capture_session_id='session-1', observation_group='session-1', leakage_group='a' * 64)
    coco_path.write_text(json.dumps(coco))
    output = tmp_path / 'reviewed'
    collect(packet, coco_path, packet / 'review.csv', output)
    record = json.loads((output / 'reviewed.jsonl').read_text())
    assert record['capture_session_id'] == record['observation_group'] == 'session-1'
    assert record['leakage_group'] == 'a' * 64
    csv_path = packet / 'review.csv'
    with csv_path.open(newline='') as file:
        reader = csv.DictReader(file)
        fields, rows = reader.fieldnames, list(reader)
    fields.append('observation_group')
    rows[0]['observation_group'] = 'different-session'
    with csv_path.open('w', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(ValueError, match='Conflicting observation_group'):
        collect(packet, coco_path, csv_path, tmp_path / 'conflicting')


def test_exchange_without_groups_keeps_packet_constraint(tmp_path):
    packet = make_packet(tmp_path)
    complete_csv(packet)
    mapping = json.loads((packet / 'image-mapping.jsonl').read_text())
    constraints = dict(capture_session_id='session-1', observation_group='session-1', leakage_group='a' * 64,
                       assets=[dict(asset_id=mapping['asset_id'], sha256=mapping['source_sha256'])])
    (packet / 'grouping-constraints.json').write_text(json.dumps(constraints))
    output = tmp_path / 'reviewed'
    collect(packet, packet / 'draft-coco.json', packet / 'review.csv', output)
    row = json.loads((output / 'reviewed.jsonl').read_text())
    assert row['capture_session_id'] == row['observation_group'] == 'session-1'
    assert row['leakage_group'] == 'a' * 64


def test_user_review_is_preserved_without_expert_promotion(tmp_path):
    packet = make_packet(tmp_path)
    complete_csv(packet)
    path = packet / 'draft-coco.json'
    coco = json.loads(path.read_text())
    coco['annotations'][0]['attributes'].update(species_id='portunus-pelagicus',
        species_review_status='user_reviewed', box_review_status='pending')
    path.write_text(json.dumps(coco))
    with pytest.raises(ValueError, match='explicit extent review'):
        collect(packet, path, packet / 'review.csv', tmp_path / 'pending')
    coco['annotations'][0]['attributes']['box_review_status'] = 'reviewed'
    path.write_text(json.dumps(coco))
    collect(packet, path, packet / 'review.csv', tmp_path / 'reviewed')
    row = json.loads((tmp_path / 'reviewed/reviewed.jsonl').read_text())
    assert row['objects'][0]['species_id'] == 'portunus-pelagicus'
    assert row['objects'][0]['species_review_status'] == 'user_reviewed'
    assert row['training_ready'] is False

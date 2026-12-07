import csv
import hashlib
import json
import random

from PIL import Image
import pytest

from ml.assemble_review_collection import assemble
from ml.audit_folder_dataset import write_audit
from ml.inventory_photos import write_inventory


def packet(tmp_path):
    source = tmp_path / 'source'
    (source / 'Mangrove').mkdir(parents=True)
    image = Image.frombytes('RGB', (40, 32), random.Random(1).randbytes(40*32*3))
    image.save(source / 'Mangrove/one.png', compress_level=0)
    image.save(source / 'Mangrove/copy.png', compress_level=9)
    Image.frombytes('RGB', (40, 32), random.Random(2).randbytes(40*32*3)).save(source / 'shore.png')
    shore_hash = hashlib.sha256((source / 'shore.png').read_bytes()).hexdigest()
    (source / 'sources.jsonl').write_text(json.dumps(dict(sha256=shore_hash,
        photo_page_url='https://example.com/photo/8', observation_group='inat-8', creator_group='observer-4',
        attribution='Credited photographer', license_code='cc-by', species_hint='hemigrapsus-sanguineus', photo_id=8)))
    log = source / 'Mangrove/collection_log.csv'
    with log.open('w', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=['sha256','status','species','page_url','image_url','occurrence_key','creator','license'])
        writer.writeheader()
        writer.writerow(dict(sha256=hashlib.sha256((source / 'Mangrove/one.png').read_bytes()).hexdigest(),
            status='downloaded',species='Cardisoma carnifex',page_url='https://example.com/occurrence/5',
            occurrence_key='5',creator='Original creator',license='https://creativecommons.org/licenses/by-nc/4.0/'))
    inventory = tmp_path / 'inventory'
    summary = write_inventory(source, inventory)
    mapping = tmp_path / 'map.json'
    mapping.write_text(json.dumps({'Mangrove': dict(species_id='cardisoma-carnifex'),
                                    '.': dict(species_id='hemigrapsus-sanguineus')}))
    audit = tmp_path / 'audit'
    write_audit(inventory, mapping, audit)
    permission = tmp_path / 'permission.json'
    permission.write_text(json.dumps(dict(inventory_sha256=summary['manifest_sha256'], training_rights=True,event_id='user-permission')))
    return source, inventory, audit, permission


def test_source_evidence_and_aliases_survive_without_approving_labels(tmp_path):
    source, inventory, audit, permission = packet(tmp_path)
    before = {p.relative_to(source):p.read_bytes() for p in source.rglob('*') if p.is_file()}
    output = tmp_path / 'curation'
    report = assemble(inventory, audit, permission, output, per_class=1)
    assert report['source_files'] == 3 and report['unique_decoded_images'] == 2
    records = [json.loads(s) for s in (output/'curation.jsonl').read_text().splitlines()]
    mangrove = next(r for r in records if r['species_hint']=='cardisoma-carnifex')
    assert len(mangrove['aliases']) == 2
    assert mangrove['creator']=='Original creator'
    assert mangrove['user_training_permission'] is True and mangrove['training_rights'] is None
    assert 'source_license_use_review' in mangrove['admission_flags']
    assert all(r['species_id'] is None and r['verification_status']=='unreviewed' and r['split']=='unassigned' for r in records)
    assert report['selected_first_review_images']==2 and not report['training_ready']
    assert {p.relative_to(source):p.read_bytes() for p in source.rglob('*') if p.is_file()}==before
    with pytest.raises(ValueError, match='exists'):
        assemble(inventory,audit,permission,output)


def test_permission_cannot_be_reused_for_changed_inventory(tmp_path):
    _, inventory, audit, permission = packet(tmp_path)
    permission.write_text(json.dumps(dict(inventory_sha256='different',training_rights=True,event_id='permission')))
    with pytest.raises(ValueError,match='checksum'):
        assemble(inventory,audit,permission,tmp_path/'out')

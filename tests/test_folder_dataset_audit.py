import hashlib
import json

import pytest

from ml.audit_folder_dataset import audit, write_audit


def packet(tmp_path):
    rows = [dict(asset_id='a', source='Asian/Varuna_litterata_01.jpg', sha256='x',
                 canonical_rgb_sha256='decoded', perceptual_hash='0000000000000001', validation_status='valid'),
            dict(asset_id='b', source='Blue/1.jpg', sha256='y', canonical_rgb_sha256='decoded',
                 perceptual_hash='0000000000000001', validation_status='valid')]
    manifest = tmp_path / 'inventory.jsonl'
    manifest.write_text(''.join(json.dumps(r) + '\n' for r in rows))
    summary = dict(manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(), source_root='source',
                   images=2, valid_images=2, unique_file_hashes=2, unique_decoded_images=1,
                   exact_duplicate_groups=[], canonical_duplicate_groups=[['a', 'b']],
                   near_duplicate_candidate_groups=[['a', 'b']])
    (tmp_path / 'summary.json').write_text(json.dumps(summary))
    mapping = {'Asian': dict(species_id='hemigrapsus-sanguineus',
                            expected_filename_prefix='Hemigrapsus_sanguineus', review_hold=True),
               'Blue': dict(species_id='portunus-pelagicus')}
    return mapping


def test_provisional_hints_cannot_become_labels_or_splits(tmp_path):
    mapping = packet(tmp_path)
    ref = tmp_path / 'frozen.jsonl'
    ref.write_text(json.dumps(dict(sha256='z', canonical_rgb_sha256='decoded', split='train',
                                    frozen_leakage_group='session', perceptual_hash='0000000000000000')))
    rows, report = audit(tmp_path, mapping, [ref])
    assert 'filename_taxon_conflicts_with_folder_hint' in rows[0]['issues']
    assert 'folder_species_review_required' in rows[0]['issues']
    assert report['cross_species_duplicate_groups']['canonical_duplicate_groups'] == [['a', 'b']]
    assert report['reference_matched_images'] == dict(sha256=0, canonical_rgb_sha256=2)
    assert report['near_reference_candidate_images'] == 2
    assert rows[0]['reference_matches']['canonical_rgb_sha256'][0]['split'] == 'train'
    assert all(r['species_id'] is None and r['training_rights'] is None and r['split'] == 'unassigned' for r in rows)
    assert not report['training_ready']


def test_changed_inventory_or_unmapped_folder_fails(tmp_path):
    mapping = packet(tmp_path)
    with pytest.raises(ValueError, match='Unmapped'):
        audit(tmp_path, {'Asian': mapping['Asian']})
    with (tmp_path / 'inventory.jsonl').open('a') as file:
        file.write('\n')
    with pytest.raises(ValueError, match='checksum'):
        audit(tmp_path, mapping)


def test_review_outputs_are_immutable_and_references_unchanged(tmp_path):
    mapping = packet(tmp_path)
    config = tmp_path / 'map.json'
    config.write_text(json.dumps(mapping))
    output = tmp_path / 'audit'
    original = (tmp_path / 'inventory.jsonl').read_bytes()
    write_audit(tmp_path, config, output)
    assert 'Varuna_litterata_01.jpg' in (output / 'review-priorities.csv').read_text()
    assert (tmp_path / 'inventory.jsonl').read_bytes() == original
    with pytest.raises(ValueError, match='exists'):
        write_audit(tmp_path, config, output)

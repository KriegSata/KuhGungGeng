import hashlib
import json
import random

from PIL import Image
import pytest

from ml.freeze_reviewed_dataset import audit_and_assign, freeze


def records(tmp_path):
    result = []
    for i in range(2):
        path = tmp_path / f'{i}.png'
        Image.frombytes('RGB', (16, 16), random.Random(i).randbytes(16 * 16 * 3)).save(path)
        result.append(dict(asset_id=f'asset-{i}', source=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                           split='unassigned', capture_session_id='session-1', observation_group='session-1',
                           creator='user_in_chat', license='permission-on-file', provenance_event_id='permission-1',
                           training_rights=True, verification_status='reviewed', reviewer='user_in_chat', crab_presence=True,
                           objects=[dict(species_id='portunus-pelagicus', species_review_status='user_reviewed',
                                         bbox_xyxy=[.1, .2, .8, .9], box_review_status='reviewed')]))
    return result


def test_whole_session_frozen_without_claiming_independent_evaluation(tmp_path):
    rows = records(tmp_path)
    manifest = tmp_path / 'reviewed.jsonl'
    manifest.write_text(''.join(json.dumps(r) + '\n' for r in rows))
    output = tmp_path / 'frozen-v1'
    report = freeze(manifest, tmp_path, output, {'session-1': 'train'})
    frozen = [json.loads(line) for line in (output / 'frozen.jsonl').read_text().splitlines()]
    assert report['images_per_split'] == {'train': 2}
    assert report['connected_leakage_groups'] == 1
    assert report['evaluation_ready'] is False
    assert all(r['objects'][0]['species_review_status'] == 'user_reviewed' for r in frozen)
    assert rows[0]['split'] == 'unassigned'
    with pytest.raises(ValueError, match='exists'):
        freeze(manifest, tmp_path, output)


def test_existing_assignment_cannot_move_or_split_shared_group(tmp_path):
    rows = records(tmp_path)
    rows[0]['split'], rows[1]['split'] = 'train', 'test'
    with pytest.raises(ValueError, match='Conflicting split'):
        audit_and_assign(rows, tmp_path)
    rows[1]['split'] = 'train'
    with pytest.raises(ValueError, match='Conflicting split'):
        audit_and_assign(rows, tmp_path, {'session-1': 'validation'})


def test_unknown_crab_is_positive_and_pending_boxes_fail(tmp_path):
    rows = records(tmp_path)
    rows[0]['objects'][0].update(species_id=None, species_review_status='uncertain')
    _, report = audit_and_assign(rows, tmp_path)
    assert report['unknown_crab_objects'] == 1
    assert report['reviewed_non_crab_images'] == 0
    rows[0]['objects'][0]['box_review_status'] = 'pending'
    with pytest.raises(ValueError, match='extent review'):
        audit_and_assign(rows, tmp_path)


def test_changed_source_and_missing_training_permission_fail(tmp_path):
    rows = records(tmp_path)
    rows[0]['training_rights'] = False
    with pytest.raises(ValueError, match='Training permission'):
        audit_and_assign(rows, tmp_path)
    rows[0]['training_rights'] = True
    (tmp_path / rows[0]['source']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='Source checksum'):
        audit_and_assign(rows, tmp_path)

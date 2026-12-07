import hashlib
import json

from PIL import Image
import pytest

from ml.export_crab_detection import export, yolo_line


def frozen_data(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    rows = []
    for i, split in enumerate(['train', 'validation', 'validation', 'test']):
        path = source / f'{i}.png'
        Image.new('RGB', (40, 20), (30 * i, 80, 90)).save(path)
        rows.append(dict(asset_id=f'asset-{i}', source=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                         split=split, width=40, height=20, frozen_leakage_group=f'group-{i}',
                         verification_status='reviewed', training_rights=True, crab_presence=i != 2,
                         objects=[] if i == 2 else [
                             dict(bbox_xyxy=[.1, .2, .7, .8], box_review_status='reviewed'),
                             dict(bbox_xyxy=[.7, .1, .9, .4], box_review_status='reviewed')]))
    frozen = tmp_path / 'frozen'
    frozen.mkdir()
    manifest = frozen / 'frozen.jsonl'
    manifest.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    (frozen / 'readiness.json').write_text(json.dumps(dict(source_root=str(source),
        frozen_manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest())))
    return frozen, rows


def test_single_class_multicrab_negative_and_center_conversion(tmp_path):
    frozen, _ = frozen_data(tmp_path)
    result = export(frozen, tmp_path / 'export')
    assert result['images'] == 3 and result['objects'] == 4
    lines = (tmp_path / 'export/labels/train/asset-0.txt').read_text().splitlines()
    assert len(lines) == 2
    assert lines[0] == '0 0.40000000 0.50000000 0.60000000 0.60000000'
    assert (tmp_path / 'export/labels/val/asset-2.txt').read_text() == ''
    assert (tmp_path / 'export/data.yaml').exists()
    assert not (tmp_path / 'export/images/test').exists()


def test_incomplete_export_does_not_create_training_config(tmp_path):
    frozen, rows = frozen_data(tmp_path)
    rows[1]['split'] = 'calibration'
    path = frozen / 'frozen.jsonl'
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    summary_path = frozen / 'readiness.json'
    summary = json.loads(summary_path.read_text())
    summary['frozen_manifest_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    summary_path.write_text(json.dumps(summary))
    result = export(frozen, tmp_path / 'export')
    assert result['training_config_available'] is False
    assert not (tmp_path / 'export/data.yaml').exists()


def test_changed_frozen_manifest_and_invalid_geometry_fail(tmp_path):
    frozen, _ = frozen_data(tmp_path)
    with (frozen / 'frozen.jsonl').open('a') as file:
        file.write('{}\n')
    with pytest.raises(ValueError, match='manifest checksum'):
        export(frozen, tmp_path / 'export')
    with pytest.raises(ValueError, match='normalized'):
        yolo_line([0, 0, float('nan'), 1])

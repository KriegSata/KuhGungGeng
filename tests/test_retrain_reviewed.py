import io
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.classifier_catalog import CLASSES
from ml.bulk_review import digest,write_json
from ml.retrain_reviewed import atomic_json,link_checked,prepare


def fixture_data(tmp_path):
    frozen=tmp_path/'frozen';frozen.mkdir()
    exported=tmp_path/'exported';exported.mkdir()
    species=sorted(CLASSES)[0]
    asset=dict(asset_id='asset-a',split='train',objects=[dict(object_id='object-a',species_id=species)])
    (frozen/'frozen.jsonl').write_text(json.dumps(asset)+'\n')
    sha=digest(frozen/'frozen.jsonl')
    write_json(frozen/'readiness.json',dict(frozen_manifest_sha256=sha,missing_species_by_split={'validation':sorted(CLASSES)[1:]}))
    write_json(frozen/'class-map.json',dict(ordered_species_ids=sorted(CLASSES)))
    write_json(exported/'export-summary.json',dict(frozen_manifest_sha256=sha))
    crop=exported/f'classification/train/{species}/object-a.jpg';crop.parent.mkdir(parents=True);crop.write_bytes(b'crop')
    image=exported/'detection/images/train/asset-a.jpg';image.parent.mkdir(parents=True);image.write_bytes(b'image')
    label=exported/'detection/labels/train/asset-a.txt';label.parent.mkdir(parents=True);label.write_bytes(b'0 .5 .5 .5 .5\n')
    (exported/'crop-manifest.jsonl').write_text(json.dumps(dict(asset_id='asset-a',object_id='object-a',split='train',species_id=species,file=crop.relative_to(exported).as_posix(),sha256=digest(crop)))+'\n')
    (exported/'detection-manifest.jsonl').write_text(json.dumps(dict(asset_id='asset-a',split='train',image=image.relative_to(exported).as_posix(),label=label.relative_to(exported).as_posix(),image_sha256=digest(image),label_sha256=digest(label)))+'\n')
    checkpoint=tmp_path/'active.pt';checkpoint.write_bytes(b'original')
    return frozen,exported,checkpoint


def test_preparation_preserves_class_indices_uses_only_train_val_and_never_starts_training(tmp_path):
    frozen,exported,checkpoint=fixture_data(tmp_path)
    output=tmp_path/'candidate'
    with patch('ml.retrain_reviewed.urlopen',return_value=io.BytesIO(b'x'*(1024*1024))):
        plan=prepare(frozen,exported,checkpoint,output)
    assert len(list((output/'data/classification/val').iterdir()))==8
    assert not list((output/'data').rglob('test')) and not list((output/'data').rglob('calibration'))
    assert checkpoint.read_bytes()==b'original'
    assert (output/'initial/species.pt').read_bytes()==checkpoint.read_bytes()
    assert json.loads((output/'status.json').read_text())['training_started'] is False
    assert plan['tasks'][0]['arguments']['amp'] and plan['tasks'][0]['arguments']['device']=='0'
    assert plan['tasks'][1]['arguments']['batch']==.85
    assert 'test:' not in (output/'data/detection/data.yaml').read_text()
    with pytest.raises(ValueError,match='exists'):
        prepare(frozen,exported,checkpoint,output)


def test_changed_exports_fail_without_modifying_active_checkpoint(tmp_path):
    frozen,exported,checkpoint=fixture_data(tmp_path)
    next((exported/'classification').rglob('*.jpg')).write_bytes(b'changed')
    with pytest.raises(ValueError,match='checksum'):
        prepare(frozen,exported,checkpoint,tmp_path/'candidate')
    assert checkpoint.read_bytes()==b'original'


def test_link_check_and_atomic_status_reject_changed_content_and_nan(tmp_path):
    source=tmp_path/'source';source.write_bytes(b'original')
    with pytest.raises(ValueError,match='checksum'):
        link_checked(source,tmp_path/'copy','bad-sha')
    status=tmp_path/'status.json';atomic_json(status,dict(status='running'))
    with pytest.raises(ValueError):
        atomic_json(status,dict(metric=float('nan')))
    assert json.loads(status.read_text())==dict(status='running')

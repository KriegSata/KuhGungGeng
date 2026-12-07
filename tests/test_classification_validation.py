import hashlib
import json
import random

from PIL import Image
import pytest

from ml.validate_classification import audit, class_metrics
from ml.train_classification import prepare


def dataset(tmp_path):
    (tmp_path / 'preparation-report.json').write_text(json.dumps({'classes': ['a', 'b']}))
    rows = []
    for i, (split, label) in enumerate((s, c) for s in ('train', 'val', 'test') for c in ('a', 'b')):
        sha = hashlib.sha256(str(i).encode()).hexdigest()
        path = tmp_path / split / label / f'{sha}.jpg'
        path.parent.mkdir(parents=True)
        Image.new('RGB', (32, 32), (i * 30, 20, 0)).save(path)
        rows.append(dict(split=split, label=label, sha256=sha, leakage_group=sha,
                         prepared_sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    write_rows(tmp_path, rows)
    return rows


def write_rows(path, rows):
    (path / 'split.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))


def test_audit_accepts_complete_frozen_data(tmp_path):
    dataset(tmp_path)
    assert audit(tmp_path)['counts']['test'] == {'a': 1, 'b': 1}


def test_class_metrics_exposes_minority_class_failure():
    report = class_metrics([[90, 10], [0, 0]], ['common', 'rare'])
    assert report['balanced_accuracy'] == .5
    assert report['per_class']['rare']['recall'] == 0
    assert report['per_class']['rare']['support'] == 10


def test_leakage_blocks_training(tmp_path):
    rows = dataset(tmp_path)
    rows[-1]['leakage_group'] = rows[0]['leakage_group']
    write_rows(tmp_path, rows)
    with pytest.raises(ValueError, match='Cross-split leakage'):
        audit(tmp_path)


def test_changed_image_blocks_training(tmp_path):
    dataset(tmp_path)
    next((tmp_path / 'val').rglob('*.jpg')).write_bytes(b'changed')
    with pytest.raises(ValueError, match='checksum'):
        audit(tmp_path)


def test_untracked_image_blocks_training(tmp_path):
    dataset(tmp_path)
    Image.new('RGB', (32, 32)).save(tmp_path / 'test' / 'a' / 'extra.jpg')
    with pytest.raises(ValueError, match='files differ'):
        audit(tmp_path)


def test_preparation_produces_auditable_dataset(tmp_path):
    source = tmp_path / 'source'
    rng = random.Random(42)
    for label in ('a', 'b'):
        (source / label).mkdir(parents=True)
        for i in range(10):
            Image.frombytes('RGB', (32, 32), rng.randbytes(32 * 32 * 3)).save(source / label / f'{i}.png')
    output = tmp_path / 'prepared'
    prepare(source, output)
    assert audit(output)['classes'] == ['a', 'b']

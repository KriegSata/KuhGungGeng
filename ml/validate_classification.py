"""Audit frozen classification data before training or held-out evaluation."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from PIL import Image


def class_metrics(matrix, labels):
    """Ultralytics matrices use predicted rows and true-label columns."""
    result = {}
    for i, label in enumerate(labels):
        correct = float(matrix[i][i])
        predicted = sum(float(v) for v in matrix[i])
        support = sum(float(row[i]) for row in matrix)
        precision = correct / predicted if predicted else 0.0
        recall = correct / support if support else 0.0
        result[label] = dict(support=int(support), precision=precision, recall=recall,
                             f1=2 * precision * recall / (precision + recall) if precision + recall else 0.0)
    return dict(per_class=result, balanced_accuracy=sum(r['recall'] for r in result.values()) / len(labels),
                macro_f1=sum(r['f1'] for r in result.values()) / len(labels))


def audit(data: Path):
    data = data.resolve()
    manifest = data / 'split.jsonl'
    rows = [json.loads(line) for line in manifest.read_text(encoding='utf-8').splitlines() if line.strip()]
    if not rows:
        raise ValueError('Empty split manifest')
    counts, groups, hashes, paths = Counter(), {}, {}, set()
    for row in rows:
        split, label = row['split'], row['label']
        if split not in {'train', 'val', 'test'} or not label or Path(label).name != label or label in {'.', '..'}:
            raise ValueError('Invalid split or class label')
        for field in ('sha256', 'leakage_group'):
            value = row[field]
            if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
                raise ValueError(f'Invalid {field}')
            if value in groups.setdefault(field, {}) and groups[field][value] != split:
                raise ValueError(f'Cross-split leakage: {field}={value}')
            groups[field][value] = split
        path = data / split / label / (row['sha256'] + '.jpg')
        if path.resolve().parent != (data / split / label).resolve() or path.is_symlink():
            raise ValueError('Unsafe image path')
        if path in paths:
            raise ValueError(f'Duplicate manifest image: {path}')
        paths.add(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if row.get('prepared_sha256') != digest:
            raise ValueError(f'Missing or changed prepared checksum: {path}; prepare a new dataset')
        if digest in hashes:
            raise ValueError(f'Duplicate normalized image: {path}')
        hashes[digest] = split
        with Image.open(path) as image:
            image.verify()
        counts[split, label] += 1
    labels = sorted({row['label'] for row in rows})
    preparation = json.loads((data / 'preparation-report.json').read_text(encoding='utf-8'))
    if labels != sorted(preparation['classes']):
        raise ValueError('Manifest classes differ from preparation report')
    if len(labels) < 2 or any(not counts[s, label] for s in ('train', 'val', 'test') for label in labels):
        raise ValueError('Every class must occur in train, val, and test')
    actual = {p for s in ('train', 'val', 'test') for p in (data / s).rglob('*') if p.is_file()}
    if actual != paths:
        raise ValueError('Dataset files differ from frozen manifest')
    return dict(manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
                classes=labels, counts={s: {c: counts[s, c] for c in labels} for s in ('train', 'val', 'test')})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    parser.add_argument('--model', type=Path, help='Explicitly evaluate this candidate on sealed test data')
    parser.add_argument('--output', type=Path, default=Path('runs/evaluation'))
    parser.add_argument('--device', default='0')
    args = parser.parse_args()
    report = audit(args.data)
    if args.model:
        from ultralytics import YOLO
        model = YOLO(str(args.model))
        if model.task != 'classify' or [model.names[i] for i in range(len(model.names))] != report['classes']:
            raise ValueError('Checkpoint task/classes do not match the dataset')
        metrics = model.val(data=str(args.data.resolve()), split='test', imgsz=224,
                            device=args.device, workers=0, plots=True,
                            project=str(args.output.resolve()), name='heldout')
        report.update(metrics={k: float(v) for k, v in metrics.results_dict.items()},
                      model_sha256=hashlib.sha256(args.model.read_bytes()).hexdigest(),
                      approved_for_release=False, split='test')
        report.update(class_metrics(metrics.confusion_matrix.matrix, report['classes']))
        report['confusion_matrix_predicted_rows'] = metrics.confusion_matrix.matrix.tolist()
        destination = Path(metrics.save_dir) / 'evaluation.json'
        destination.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()

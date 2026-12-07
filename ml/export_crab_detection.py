"""Export frozen train/validation data for a single-class crab detector. No training."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path

from PIL import Image, ImageOps


def yolo_line(box):
    if len(box) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in box):
        raise ValueError('Invalid normalized box')
    x1, y1, x2, y2 = box
    if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
        raise ValueError('Box outside normalized bounds')
    # YOLO uses center xywh, not the top-left xywh used by COCO.
    return f'0 {(x1 + x2) / 2:.8f} {(y1 + y2) / 2:.8f} {x2 - x1:.8f} {y2 - y1:.8f}'


def export(frozen_directory, output, source_root=None):
    if output.exists():
        raise ValueError('Export exists; use a new version')
    manifest = frozen_directory / 'frozen.jsonl'
    report = json.loads((frozen_directory / 'readiness.json').read_text(encoding='utf-8'))
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != report['frozen_manifest_sha256']:
        raise ValueError('Frozen manifest checksum mismatch')
    root = (source_root or Path(report['source_root'])).resolve(strict=True)
    records = [json.loads(line) for line in manifest.read_text(encoding='utf-8').splitlines() if line.strip()]
    assignments = defaultdict(set)
    for row in records:
        assignments[row['frozen_leakage_group']].add(row['split'])
    if any(len(splits) > 1 for splits in assignments.values()):
        raise ValueError('Frozen leakage group crosses split boundaries')
    selected, seen_assets = [], set()
    for row in records:
        if row['split'] not in {'train', 'validation'}:
            continue  # No calibration or sealed-test images in this training export.
        if row.get('verification_status') != 'reviewed' or row.get('training_rights') is not True:
            raise ValueError('Export requires human review and training permission')
        asset_id = row['asset_id']
        if asset_id in seen_assets or not asset_id.startswith('asset-') or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789-' for c in asset_id):
            raise ValueError('Duplicate or unsafe asset ID')
        seen_assets.add(asset_id)
        path = (root / row['source']).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('Source image missing or outside source root')
        if hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('Source checksum mismatch')
        if not isinstance(row['crab_presence'], bool) or row['crab_presence'] != bool(row['objects']):
            raise ValueError('Unreviewed empty annotations cannot become detector negatives')
        lines = []
        for obj in row['objects']:
            if obj.get('box_review_status') not in {'reviewed', 'reviewed_via_image_csv'}:
                raise ValueError('Box extent not reviewed')
            lines.append(yolo_line(obj['bbox_xyxy']))
        selected.append((row, path, lines))
    if not selected:
        raise ValueError('No training/validation images available for export')
    output.mkdir(parents=True)
    exported = []
    for row, path, lines in selected:
        split = 'val' if row['split'] == 'validation' else 'train'
        image_path = output / 'images' / split / (row['asset_id'] + '.jpg')
        label_path = output / 'labels' / split / (row['asset_id'] + '.txt')
        image_path.parent.mkdir(parents=True, exist_ok=True)
        label_path.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image).convert('RGB')
            if image.size != (row['width'], row['height']):
                raise ValueError('Source dimensions no longer match frozen manifest')
            image.save(image_path, quality=95)
        label_path.write_text(''.join(line + '\n' for line in lines), encoding='utf-8')
        exported.append(dict(asset_id=row['asset_id'], split=row['split'], objects=len(lines),
                             image=image_path.relative_to(output).as_posix(),
                             label=label_path.relative_to(output).as_posix(),
                             image_sha256=hashlib.sha256(image_path.read_bytes()).hexdigest(),
                             label_sha256=hashlib.sha256(label_path.read_bytes()).hexdigest()))
    counts = Counter(row['split'] for row in exported)
    positives = Counter(row['split'] for row in exported if row['objects'] > 0)
    ready = positives['train'] > 0 and positives['validation'] > 0
    if ready:
        (output / 'data.yaml').write_text(f'path: {json.dumps(output.resolve().as_posix())}\ntrain: images/train\nval: images/val\nnames:\n  0: crab\n', encoding='utf-8')
    summary = dict(task='single_class_crab_detection', detector_classes={'0': 'crab'}, images=len(exported),
                   objects=sum(row['objects'] for row in exported), images_per_split=dict(counts),
                   positive_images_per_split=dict(positives),
                   source_frozen_manifest_sha256=report['frozen_manifest_sha256'],
                   training_config_available=ready, training_started=False, approved_for_release=False,
                   blockers=[] if ready else ['Both training and independent validation need reviewed positive crabs; data.yaml deliberately omitted'],
                   note='Species do not change detector class. Reviewed unknown crabs are positive; reviewed non-crab images have empty labels.')
    (output / 'export-manifest.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in exported), encoding='utf-8')
    (output / 'export-summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('frozen_directory', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--source-root', type=Path)
    args = parser.parse_args()
    print(json.dumps(export(args.frozen_directory, args.output, args.source_root), indent=2))

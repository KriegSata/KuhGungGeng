"""Snapshot classifier-only predictions on a reviewed training shard, never sealed data.

This diagnostic bypasses detection and image-quality rejection and uses reviewed
boxes. Its scores are not an independent accuracy or end-to-end latency benchmark.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import platform
from time import perf_counter

from PIL import Image, ImageOps


def capture(manifest, source_root, checkpoint, output):
    if output.exists():
        raise ValueError('Output exists; choose a new diagnostic version')
    manifest_hash = hashlib.sha256(manifest.read_bytes()).hexdigest()
    readiness = json.loads((manifest.parent / 'readiness.json').read_text(encoding='utf-8'))
    if readiness['frozen_manifest_sha256'] != manifest_hash:
        raise ValueError('Frozen manifest checksum mismatch')
    records = [json.loads(line) for line in manifest.read_text(encoding='utf-8').splitlines() if line.strip()]
    if not records or any(r['split'] != 'train' for r in records):
        raise ValueError('Diagnostic accepts only an explicitly frozen training shard')
    root = source_root.resolve(strict=True)
    crops = []
    for row in records:
        source = (root / row['source']).resolve(strict=True)
        if not source.is_relative_to(root) or hashlib.sha256(source.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('Source checksum/path mismatch')
        if row['verification_status'] != 'reviewed' or row['training_rights'] is not True:
            raise ValueError('Reviewed, permission-backed images required')
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image).convert('RGB')
            for obj in row['objects']:
                if obj.get('species_review_status') not in {'user_reviewed', 'expert_reviewed'} or not obj.get('species_id'):
                    raise ValueError('Reviewed known species required')
                if obj.get('box_review_status') not in {'reviewed', 'reviewed_via_image_csv'}:
                    raise ValueError('Reviewed box required')
                x1, y1, x2, y2 = obj['bbox_xyxy']
                if not (all(math.isfinite(v) for v in (x1, y1, x2, y2)) and 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
                    raise ValueError('Invalid reviewed bounds')
                bounds = (math.floor(x1 * image.width), math.floor(y1 * image.height),
                          math.ceil(x2 * image.width), math.ceil(y2 * image.height))
                crops.append((row, obj, image.crop(bounds)))
    if not crops:
        raise ValueError('No reviewed crops')
    os.environ.setdefault('YOLO_CONFIG_DIR', str(Path('.cache').resolve()))
    os.environ['YOLO_AUTOINSTALL'] = 'false'
    import torch
    import ultralytics
    from ultralytics import YOLO
    checkpoint_hash = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    model = YOLO(str(checkpoint), task='classify')
    labels = [model.names[i] for i in range(len(model.names))]
    if model.task != 'classify' or len(labels) < 2 or len(labels) != len(set(labels)):
        raise ValueError('Invalid classifier task/class ordering')
    if any(obj['species_id'] not in labels for _, obj, _ in crops):
        raise ValueError('Reviewed species missing from checkpoint')
    metadata = dict(path=str(checkpoint.resolve()), sha256=checkpoint_hash, labels=labels,
                    date=model.ckpt.get('date'), ultralytics_version=model.ckpt.get('version'),
                    epoch=model.ckpt.get('epoch'), train_args=model.ckpt.get('train_args'),
                    historical_train_metrics=model.ckpt.get('train_metrics'),
                    historical_metrics_independently_verified=False)
    for _ in range(5):
        model.predict(source=crops[0][2], imgsz=224, device='cpu', verbose=False)
    predictions = []
    for row, obj, crop in crops:
        start = perf_counter()
        result = model.predict(source=crop, imgsz=224, device='cpu', verbose=False)[0]
        scores = [float(v) for v in result.probs.data.cpu().tolist()]
        elapsed = (perf_counter() - start) * 1000
        if len(scores) != len(labels) or not all(math.isfinite(v) and 0 <= v <= 1 for v in scores) or abs(sum(scores) - 1) > 1e-4:
            raise ValueError('Invalid full probability vector')
        order = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)
        top, second = order[:2]
        margin = scores[top] - scores[second]
        accepted = scores[top] >= .70 and margin >= .15
        predictions.append(dict(asset_id=row['asset_id'], object_id=obj['object_id'],
                                source_sha256=row['sha256'], split=row['split'],
                                true_species_id=obj['species_id'], probabilities=scores,
                                top1_species_id=labels[top], top1_confidence=scores[top], margin=margin,
                                accepted_by_score_rule=accepted,
                                correct=labels[top] == obj['species_id'], classifier_call_ms=elapsed))
    n = len(predictions)
    accepted = [r for r in predictions if r['accepted_by_score_rule']]
    times = sorted(r['classifier_call_ms'] for r in predictions)
    report = dict(schema_version='shellfie.classifier-diagnostic.v1',
                  manifest_sha256=manifest_hash, model_sha256=checkpoint_hash, ordered_species_ids=labels,
                  images=len(records), crops=n, split='train', independent_evaluation=False,
                  inference=dict(device='cpu', precision='float32', imgsz=224, batch=1, warmup_calls=5,
                                 crop_policy='reviewed xyxy, EXIF transpose, floor/ceil pixel bounds'),
                  policy=dict(top1_threshold=.70, margin_threshold=.15, image_quality_gate_applied=False),
                  top1_correct=sum(r['correct'] for r in predictions), top1_accuracy=sum(r['correct'] for r in predictions) / n,
                  accepted=len(accepted), abstained=n-len(accepted), coverage=len(accepted)/n,
                  accepted_correct=sum(r['correct'] for r in accepted),
                  selective_accuracy=sum(r['correct'] for r in accepted)/len(accepted) if accepted else None,
                  per_species={label: dict(support=sum(r['true_species_id']==label for r in predictions),
                                           top1_correct=sum(r['true_species_id']==label and r['correct'] for r in predictions),
                                           accepted=sum(r['true_species_id']==label and r['accepted_by_score_rule'] for r in predictions),
                                           wrong_named=sum(r['true_species_id']==label and r['accepted_by_score_rule'] and not r['correct'] for r in predictions))
                               for label in sorted({r['true_species_id'] for r in predictions})},
                  top1_prediction_counts=dict(Counter(r['top1_species_id'] for r in predictions)),
                  classifier_call_ms=dict(median=times[n//2] if n%2 else (times[n//2-1]+times[n//2])/2,
                                          p95=times[math.ceil(.95*n)-1]),
                  environment=dict(python=platform.python_version(), torch=torch.__version__,
                                   ultralytics=ultralytics.__version__), approved_for_release=False,
                  limitations=['Single correlated training session; only two species; previous exposure not established',
                               'Reviewed boxes bypass detector/verification and image-quality gates; not API accuracy',
                               'Score thresholds mirror current classifier, without calibration or unknown-species guarantees',
                               '59 crops are below the 100-frame latency protocol; timings exclude loading/cropping/detection/API',
                               'No tracking, unknown species, negatives or candidate improvement measured'])
    if hashlib.sha256(checkpoint.read_bytes()).hexdigest() != checkpoint_hash:
        raise ValueError('Checkpoint changed during capture')
    output.mkdir(parents=True)
    prediction_path = output / 'predictions.jsonl'
    prediction_path.write_text(''.join(json.dumps(r) + '\n' for r in predictions), encoding='utf-8')
    report['predictions_sha256'] = hashlib.sha256(prediction_path.read_bytes()).hexdigest()
    (output / 'checkpoint-metadata.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    (output / 'summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('source_root', type=Path)
    parser.add_argument('checkpoint', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(capture(args.manifest, args.source_root, args.checkpoint, args.output), indent=2))

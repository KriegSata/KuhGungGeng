"""Fit a versioned, partial-support calibration candidate without changing runtime models."""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path

import numpy as np

from .bulk_review import digest, write_json
from .evaluate_reviewed_validation import capture, summarize
from .prepare_reviewed_training import load, lines, save_lines


def probabilities(values, temperature=1.):
    array = np.asarray(values, dtype=np.float64)
    if (array.ndim != 2 or array.shape[1] < 2 or not np.isfinite(array).all()
            or (array < 0).any() or (array > 1).any() or not np.allclose(array.sum(1), 1, atol=1e-4)
            or not np.isfinite(temperature) or temperature <= 0):
        raise ValueError('Need normalized full probability vectors and positive temperature')
    # Original logits are unavailable. Temperature scaling uses log probabilities with an explicit floor.
    logits = np.log(np.maximum(array, 1e-12)) / temperature
    logits -= logits.max(axis=1, keepdims=True)
    result = np.exp(logits)
    return result / result.sum(axis=1, keepdims=True)


def group_weights(rows):
    counts = Counter(row['frozen_leakage_group'] for row in rows)
    weights = np.array([1/counts[row['frozen_leakage_group']] for row in rows], dtype=float)
    return weights / weights.sum()


def diagnostics(scores, targets, weights):
    predicted, confidence = scores.argmax(1), scores.max(1)
    correct = predicted == targets
    ece = 0.
    for i in range(15):
        mask = (confidence >= i/15) & (confidence <= (i+1)/15 if i == 14 else confidence < (i+1)/15)
        if mask.any():
            ece += abs(float(np.sum(weights[mask]*(correct[mask]-confidence[mask]))))
    return dict(group_weighted_nll=float(np.sum(weights * -np.log(np.maximum(scores[np.arange(len(scores)), targets], 1e-12)))),
                group_weighted_ece15=ece)


def fit(rows, labels):
    if not rows or any(row['split'] != 'calibration' for row in rows):
        raise ValueError('Fitting requires calibration rows only')
    if len(labels) != len(set(labels)) or any(row['true_species_id'] not in labels for row in rows):
        raise ValueError('Invalid class order or ground truth')
    scores = probabilities([row['probabilities'] for row in rows])
    if scores.shape[1] != len(labels):
        raise ValueError('Class order/vector length mismatch')
    targets = np.array([labels.index(row['true_species_id']) for row in rows])
    weights = group_weights(rows)
    # Predeclared bounded grid, equal total weight per leakage group; no test predictions.
    temperatures = sorted(set([1., *np.geomspace(.5, 5., 101)]))
    temperature = min(temperatures, key=lambda t: diagnostics(probabilities(scores, t), targets, weights)['group_weighted_nll'])
    scaled = probabilities(scores, temperature)
    ordered = np.sort(scaled, axis=1)
    correct = scaled.argmax(1) == targets
    candidates = []
    for confidence in [.70, .75, .80, .85, .90, .95]:
        for margin in [.10, .15, .20, .25]:
            mask = (ordered[:, -1] >= confidence) & (ordered[:, -1]-ordered[:, -2] >= margin)
            count = int(mask.sum())
            groups = len({r['frozen_leakage_group'] for r, accepted in zip(rows, mask) if accepted})
            coverage = float(weights[mask].sum())
            error = float(weights[mask & ~correct].sum()/coverage) if coverage else None
            candidates.append(dict(confidence=confidence, margin=margin, accepted=count,
                accepted_groups=groups, group_weighted_coverage=coverage, apparent_group_weighted_error=error))
    eligible = [r for r in candidates if r['accepted'] >= 10 and r['accepted_groups'] >= 3
                and r['apparent_group_weighted_error'] <= .05]
    selected = max(eligible, key=lambda r: (r['group_weighted_coverage'], r['confidence'], r['margin'])) if eligible else None
    return dict(temperature=float(temperature), probability_transform='softmax(log(max(p,1e-12))/T)',
        calibration_groups=len(set(row['frozen_leakage_group'] for row in rows)),
        supported_species=sorted({row['true_species_id'] for row in rows}),
        unsupported_species=[label for label in labels if label not in {row['true_species_id'] for row in rows}],
        raw_diagnostics=diagnostics(scores, targets, weights), scaled_diagnostics=diagnostics(scaled, targets, weights),
        selected_thresholds=selected, threshold_candidates=candidates,
        threshold_selection_rule='Max group-weighted coverage with apparent error<=.05, >=10 accepted crops and >=3 accepted groups; stricter thresholds break ties',
        apparent_fit_only=True, guarantees_false_acceptance=False)


def evaluate(rows, labels, fitted):
    scaled = probabilities([row['probabilities'] for row in rows], fitted['temperature'])
    values = copy.deepcopy(rows)
    for row, vector in zip(values, scaled, strict=True):
        row['probabilities'] = vector.tolist()
    thresholds = fitted['selected_thresholds']
    if thresholds is None:
        return dict(status='no_supported_operating_point')
    return summarize(values, labels, thresholds['confidence'], thresholds['margin'])


def run(frozen, checkpoint, validation, output):
    if output.exists():
        raise ValueError('Output exists; use a new calibration version')
    validation_report = load(validation/'summary.json')
    if (validation_report['model_sha256'] != digest(checkpoint)
            or validation_report['manifest_sha256'] != digest(frozen/'frozen.jsonl')
            or validation_report['predictions_sha256'] != digest(validation/'predictions.jsonl')):
        raise ValueError('Validation cache/model/dataset identity mismatch')
    capture(frozen, checkpoint, output/'raw-calibration', batch=64, split='calibration')
    raw = load(output/'raw-calibration/summary.json')
    labels = raw['ordered_species_ids']
    if labels != validation_report['ordered_species_ids']:
        raise ValueError('Class order changed')
    rows = list(lines(output/'raw-calibration/predictions.jsonl'))
    fitted = fit(rows, labels)
    validation_rows = list(lines(validation/'predictions.jsonl'))
    if any(row['split'] != 'validation' for row in validation_rows):
        raise ValueError('Only cached development validation may be evaluated')
    if {row['frozen_leakage_group'] for row in rows} & {row['frozen_leakage_group'] for row in validation_rows}:
        raise ValueError('Calibration and validation groups overlap')
    report = dict(schema_version='shellfie.partial-calibration.v1', status='candidate_only',
        model_sha256=digest(checkpoint), frozen_manifest_sha256=digest(frozen/'frozen.jsonl'),
        ordered_species_ids=labels, calibration_crops=len(rows), **fitted,
        raw_metrics=raw['metrics'], calibration_apparent_metrics=evaluate(rows, labels, fitted),
        cached_validation_metrics=evaluate(validation_rows, labels, fitted),
        cached_validation_before=validation_report['metrics'],
        activated=False, sealed_test_evaluated=False, approved_for_release=False,
        limitations=['Calibration support covers two species only; six species remain uncalibrated/unvalidated.',
            'Threshold fit error is apparent, not an independent error bound or unknown/non-crab rejection evidence.',
            'Native reviewed classifier crops bypass detector/crop verification and live EMA; no temporal calibration claim.',
            'Development validation was used in model selection; this is not sealed final evaluation.',
            'No per-class thresholds, energy-based OOD claim, runtime configuration change or model promotion.'])
    write_json(output/'calibration.json', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = run(Path('data/curation/crab-training-frozen-v2'),
        Path('runs/reviewed-retrain-v1/artifacts/classifier/weights/best.pt'),
        Path('runs/reviewed-retrain-v1/evaluation/classifier-validation'), args.output)
    print(json.dumps({k: result[k] for k in ['calibration_crops', 'temperature', 'selected_thresholds', 'supported_species']}, indent=2))

"""Audit reviewed images and freeze explicit, leakage-group-safe assignments."""
import argparse
from collections import Counter, defaultdict
import copy
import hashlib
import json
import math
from pathlib import Path

from backend.classifier_catalog import CLASSES
from .inventory_photos import image_identity


SPLITS = {'train', 'validation', 'calibration', 'test', 'unassigned'}


def audit_and_assign(records, source_root, session_plan=None, expected_species=None):
    records = copy.deepcopy(records)
    if not records:
        raise ValueError('Reviewed collection is empty')
    source_root = source_root.resolve(strict=True)
    plan = session_plan or {}
    if any(split not in SPLITS for split in plan.values()):
        raise ValueError('Session plan uses a noncanonical split')
    if set(plan) - {r.get('capture_session_id') for r in records}:
        raise ValueError('Session plan refers to an absent capture session')
    ids, hashes, labels, status_counts = set(), set(), Counter(), Counter()
    parents = list(range(len(records)))

    def find(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    seen = {}
    for i, row in enumerate(records):
        if row['asset_id'] in ids:
            raise ValueError('Duplicate asset ID')
        ids.add(row['asset_id'])
        if row.get('verification_status') != 'reviewed' or not row.get('reviewer'):
            raise ValueError('Image must have completed human review')
        if row.get('training_rights') is not True or not row.get('creator') or not row.get('license'):
            raise ValueError('Training permission and creator/license are required')
        if row['license'] == 'permission-on-file' and not row.get('provenance_event_id'):
            raise ValueError('Permission-on-file needs a provenance evidence reference')
        if not row.get('capture_session_id') or not row.get('observation_group'):
            raise ValueError('Capture/observation grouping is required before freezing')
        if row.get('split', 'unassigned') not in SPLITS:
            raise ValueError('Reviewed row uses a noncanonical split')
        path = (source_root / row['source']).resolve()
        if not path.is_relative_to(source_root) or not path.is_file():
            raise ValueError('Source image is missing or outside the source root')
        if hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('Source checksum mismatch')
        if row['sha256'] in hashes:
            raise ValueError('Duplicate source bytes; deduplicate before freezing')
        hashes.add(row['sha256'])
        row.update(image_identity(path))
        if not isinstance(row.get('crab_presence'), bool) or row['crab_presence'] != bool(row['objects']):
            raise ValueError('Reviewed crab presence conflicts with object count')
        for obj in row['objects']:
            bbox = obj['bbox_xyxy']
            if len(bbox) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in bbox):
                raise ValueError('Invalid reviewed box coordinates')
            x1, y1, x2, y2 = bbox
            if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
                raise ValueError('Reviewed box is outside normalized image bounds')
            if obj.get('box_review_status') not in {'reviewed', 'reviewed_via_image_csv'}:
                raise ValueError('Box extent review must be complete')
            species = obj.get('species_id')
            status = obj.get('species_review_status')
            if species is not None:
                if species not in CLASSES or status not in {'user_reviewed', 'expert_reviewed'}:
                    raise ValueError('Known species needs a recognized reviewed label')
                labels[species] += 1
            status_counts[status or 'unknown'] += 1
        for field in ('sha256', 'canonical_rgb_sha256', 'capture_session_id', 'observation_group', 'leakage_group', 'creator'):
            value = row.get(field)
            if value:
                key = (field, value)
                if key in seen:
                    parents[find(i)] = find(seen[key])
                seen[key] = i
    groups = defaultdict(list)
    for i, row in enumerate(records):
        groups[find(i)].append(row)
    for group in groups.values():
        assignments = {r['split'] for r in group if r.get('split', 'unassigned') != 'unassigned'}
        assignments.update(plan[r['capture_session_id']] for r in group
                           if plan.get(r['capture_session_id'], 'unassigned') != 'unassigned')
        if len(assignments) > 1:
            raise ValueError('Conflicting split assignments within a connected leakage group')
        split = next(iter(assignments), 'unassigned')
        group_id = hashlib.sha256('|'.join(sorted(r['asset_id'] for r in group)).encode()).hexdigest()
        for row in group:
            row.update(split=split, frozen_leakage_group=group_id,
                       schema_version='shellfie.dataset.v1', approved_for_release=False)
    records.sort(key=lambda r: r['asset_id'])
    class_counts = {split: Counter() for split in SPLITS}
    split_groups = {split: set() for split in SPLITS}
    for row in records:
        split_groups[row['split']].add(row['frozen_leakage_group'])
        class_counts[row['split']].update(o['species_id'] for o in row['objects'] if o.get('species_id'))
    expected = sorted(expected_species if expected_species is not None else CLASSES)
    if set(expected) - set(CLASSES):
        raise ValueError('Unregistered expected species IDs')
    missing = {split: [c for c in expected if not class_counts[split][c]]
               for split in ('train', 'validation', 'calibration', 'test')}
    evaluation_ready = all(split_groups[s] and not missing[s]
                           for s in ('validation', 'calibration', 'test'))
    report = dict(images=len(records), objects=sum(len(r['objects']) for r in records),
                  species_counts=dict(labels), species_review_status_counts=dict(status_counts),
                  independent_capture_sessions=len({r['capture_session_id'] for r in records}),
                  connected_leakage_groups=len(groups),
                  images_per_split=dict(Counter(r['split'] for r in records)),
                  groups_per_split={s: len(split_groups[s]) for s in sorted(SPLITS)},
                  species_per_split={s: dict(class_counts[s]) for s in sorted(SPLITS)},
                  expected_species_ids=expected, missing_species_by_split=missing,
                  reviewed_non_crab_images=sum(not r['crab_presence'] for r in records),
                  unknown_crab_objects=sum(o.get('species_id') is None for r in records for o in r['objects']),
                  collection_integrity_passed=True, evaluation_ready=bool(evaluation_ready),
                  full_training_and_evaluation_ready=bool(evaluation_ready and not missing['train']),
                  approved_for_release=False,
                  limitations=['User-reviewed labels remain user-reviewed; no expert promotion',
                               'No model training or accuracy/tracking evaluation performed',
                               'Connected groups include same creator/source; future cross-session data must respect this grouping',
                               'Perceptual hashes are recorded; unresolved cross-source near-duplicate candidates still need review'])
    return records, report


def freeze(manifest, source_root, output, session_plan=None):
    if output.exists():
        raise ValueError('Frozen output exists; choose a new version')
    records = [json.loads(line) for line in manifest.read_text(encoding='utf-8').splitlines() if line.strip()]
    frozen, report = audit_and_assign(records, source_root, session_plan)
    report.update(source_manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
                  source_root=str(source_root.resolve()), session_plan=session_plan or {})
    output.mkdir(parents=True)
    path = output / 'frozen.jsonl'
    path.write_text(''.join(json.dumps(row) + '\n' for row in frozen), encoding='utf-8')
    report['frozen_manifest_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    (output / 'readiness.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    (output / 'class-map.json').write_text(json.dumps(dict(detector={0: 'crab'},
        expected_species_ids=report['expected_species_ids'], observed_species_ids=sorted(report['species_counts'])), indent=2), encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('source_root', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--plan', type=Path, help='JSON mapping capture session IDs to explicit canonical splits')
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text(encoding='utf-8')) if args.plan else {}
    print(json.dumps(freeze(args.manifest, args.source_root, args.output, plan), indent=2))

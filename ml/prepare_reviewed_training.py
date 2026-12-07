"""Prepare a versioned dataset from completed bulk review, without training.

Pending suitability/count cases and deferred copies stay out. Unknown capture
groups and historical exposure are restricted to training, never random holdout.
"""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil

from PIL import Image, ImageOps

from backend.classifier_catalog import CLASSES
from .bulk_review import digest, write_json
from .export_crab_detection import yolo_line
from .inventory_photos import near_duplicate_components

SPLITS = ('train', 'validation', 'calibration', 'test')
HOLD_FIELDS = ('part_or_molt_training_use_pending', 'special_training_use_pending', 'crowd_completeness_review')


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def lines(path):
    return [json.loads(s) for s in Path(path).read_text(encoding='utf-8').splitlines() if s.strip()]


def save_lines(path, rows):
    Path(path).write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')


def select_reviewed(inventory, coco, state):
    """Image-level gates: never crop a partly reviewed image into admission."""
    by = defaultdict(list)
    for obj in coco['annotations']:
        by[obj['image_id']].append(obj)
    images = {i['review_id']: i for i in coco['images']}
    excluded = set(state['excluded_review_ids'])
    deferred = set(state['review_deduplication']['deferred_duplicate_review_ids'])
    if excluded & deferred:
        raise ValueError('Excluded and deferred review scopes conflict')
    holds = {key: set(state.get(key, [])) for key in HOLD_FIELDS}
    selected, decisions = [], []
    for original in inventory:
        row = deepcopy(original)
        rid = row['review_id']
        reasons = [key for key, ids in holds.items() if rid in ids]
        image = images.get(rid)
        objects = by.get(image['id'], []) if image else []
        if rid in excluded:
            decision = 'excluded_by_user'
        elif rid in deferred:
            decision = 'deferred_copy_unreviewed'
        elif not objects or any(a['attributes'].get('box_review_status') != 'reviewed'
                                or a['attributes'].get('species_review_status') != 'user_reviewed'
                                or a['attributes'].get('species_id') not in CLASSES for a in objects):
            decision = 'held_incomplete_annotation'
        else:
            for a in objects:
                for flag in a['attributes'].get('admission_flags', []):
                    if 'training_use_review' in flag or flag.endswith('_use_review') or flag in {
                        'possible_artificial_crab_presence_review', 'instance_count_or_isolated_part_review'
                    }:
                        reasons.append('object_flag:' + flag)
            if any(a['attributes'].get('instance_completeness_admission_pending')
                   or a['attributes'].get('admission_status', '').startswith('held') for a in objects):
                reasons.append('annotation_admission_hold')
            if not row.get('user_training_permission') or not row.get('provenance_event_id'):
                reasons.append('training_permission_not_recorded')
            decision = 'held_for_training_suitability' if reasons else 'admitted'
        decisions.append(dict(review_id=rid, asset_id=row['asset_id'], decision=decision,
                              reasons=sorted(set(reasons)), use_as_negative=False,
                              source=row['source'], sha256=row['sha256'], aliases=row['aliases']))
        if decision != 'admitted':
            continue
        if (image['sha256'], image['width'], image['height']) != (row['sha256'], row['width'], row['height']):
            raise ValueError('Inventory and reviewed native image disagree')
        row.update(schema_version='shellfie.dataset.v2', verification_status='reviewed', reviewer='user_in_chat',
                   crab_presence=True, training_rights=True, split='unassigned', admission_status='admitted',
                   approved_for_release=False, training_ready=False, objects=[])
        for a in objects:
            x, y, w, h = a['bbox']
            # COCO arithmetic may exceed an exact edge by ~1e-13 px.
            # Reject meaningful overflow; bound only floating-point roundoff.
            eps = 1e-8
            if not all(math.isfinite(v) for v in (x, y, w, h)) or not (-eps <= x < x+w <= row['width']+eps and -eps <= y < y+h <= row['height']+eps):
                raise ValueError('Invalid reviewed native geometry')
            row['objects'].append(dict(object_id=f"{row['asset_id']}-object-{a['id']}",
                                       bbox_xyxy=[max(0,x/row['width']), max(0,y/row['height']), min(1,(x+w)/row['width']), min(1,(y+h)/row['height'])],
                                       species_id=a['attributes']['species_id'], species_review_status='user_reviewed',
                                       box_review_status='reviewed', review_attributes=deepcopy(a['attributes'])))
        selected.append(row)
    return selected, decisions


def provenance_keys(row):
    """Use stable observer IDs; CC0 attribution text is not a photographer ID."""
    keys = []
    for key in ('sha256', 'canonical_rgb_sha256', 'capture_session_id', 'observation_group', 'leakage_group'):
        if row.get(key):
            keys.append((key, row[key]))
    for alias in row.get('aliases', []):
        if alias.get('sha256'):
            keys.append(('sha256', alias['sha256']))
    sources = row.get('source_evidence', [])
    if not sources:
        keys.append(('creator', row.get('creator') or 'user_in_chat'))
    for source in sources:
        for key in ('observation_group', 'creator_group'):
            if source.get(key):
                keys.append((key, source[key]))
        creator = (source.get('creator') or '').strip().casefold()
        if creator and creator not in {'no rights reserved', 'unknown', 'anonymous'}:
            keys.append(('creator', creator))
        for url in (source.get('source_url'), source.get('image_url')):
            if url:
                keys.append(('source_url', url.rstrip('/')))
                match = re.search(r'(?:photos/|photos\.)(\d+)', url)
                if match:
                    keys.append(('inaturalist_photo_id', match[1]))
        if source.get('photo_id'):
            keys.append(('inaturalist_photo_id', str(source['photo_id'])))
    # Old QA manifests contain observation/photo URLs but no source_evidence.
    for url in (row.get('source_url'), row.get('source'), row.get('photo')):
        if isinstance(url, str) and url.startswith('http'):
            keys.append(('source_url', url.rstrip('/')))
            match = re.search(r'/photos/(\d+)', url)
            if match:
                keys.append(('inaturalist_photo_id', match[1]))
            match = re.search(r'/observations/(\d+)', url)
            if match:
                keys.append(('observation_group', 'inaturalist-observation-' + match[1]))
    return keys


def group_and_assign(inventory, admitted, anchors=(), references=(), duplicate_edges=(), seed=42):
    """Group all representatives, including rejected/deferred bridging images.

    A perceptual candidate joins leakage groups conservatively. It never removes
    an image or transfers review. No capture session is invented for missing data.
    """
    nodes = [deepcopy(r) for r in inventory] + [deepcopy(r) for r in anchors] + [deepcopy(r) for r in references]
    parents = list(range(len(nodes)))
    def find(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    def union(i, j):
        parents[find(i)] = find(j)
    seen, rid_index = {}, {}
    for i, row in enumerate(nodes):
        if row.get('review_id'):
            rid_index[row['review_id']] = i
        for key in provenance_keys(row):
            if key in seen:
                union(i, seen[key])
            seen[key] = i
    hash_nodes = [(i, int(row['perceptual_hash'], 16)) for i, row in enumerate(nodes) if row.get('perceptual_hash')]
    for group in near_duplicate_components([h for _, h in hash_nodes]):
        for j in group[1:]:
            union(hash_nodes[group[0]][0], hash_nodes[j][0])
    for left, right in duplicate_edges:
        if left not in rid_index or right not in rid_index:
            raise ValueError('Verified duplicate edge points outside inventory')
        union(rid_index[left], rid_index[right])
    groups = defaultdict(list)
    for i in range(len(nodes)):
        groups[find(i)].append(i)
    selected_ids = {r['asset_id'] for r in admitted}
    targets = {r['asset_id']: deepcopy(r) for r in admitted}
    if len(targets) != len(admitted):
        raise ValueError('Duplicate admitted asset IDs')
    for row in anchors:
        if row['asset_id'] in targets:
            raise ValueError('Anchor asset already in expanded collection')
        targets[row['asset_id']] = deepcopy(row)
    assignments, ledger = {}, []
    for members in groups.values():
        group_nodes = [nodes[i] for i in members]
        identities = sorted({r.get('canonical_rgb_sha256') or r.get('sha256') or str(i)
                             for i, r in zip(members, group_nodes)})
        group_id = hashlib.sha256('|'.join(identities).encode()).hexdigest()
        reasons = set()
        for i, row in zip(members, group_nodes):
            if i >= len(inventory) + len(anchors):
                reasons.add('historical_exposure_or_previous_qa')
            elif i >= len(inventory):
                reasons.add('existing_frozen_training_assignment')
            if not row.get('source_evidence') and not row.get('capture_session_id'):
                reasons.add('unknown_capture_pool_train_only')
            for source in row.get('source_evidence', []):
                creator = (source.get('creator') or '').strip().casefold()
                known_creator = source.get('creator_group') or creator not in {'', 'no rights reserved', 'unknown', 'anonymous'}
                if not source.get('observation_group') or not known_creator:
                    reasons.add('source_grouping_incomplete_train_only')
            if row.get('historical_matches'):
                reasons.add('historical_source_overlap')
        # Historical reference partitions are conservatively exposure markers;
        # only genuinely frozen anchor assignments are binding here.
        anchor_splits = {nodes[i]['split'] for i in members if len(inventory) <= i < len(inventory)+len(anchors)}
        if anchor_splits - {'train'}:
            raise ValueError('Only existing training anchors supported; preserve other frozen sets separately')
        bucket = int(hashlib.sha256(f'{seed}:{group_id}'.encode()).hexdigest()[:8], 16) / 2**32
        split = 'train' if reasons or bucket < .60 else 'validation' if bucket < .75 else 'calibration' if bucket < .85 else 'test'
        for row in group_nodes:
            asset = row.get('asset_id')
            if asset in targets:
                assignments[asset] = (group_id, split, sorted(reasons))
        ledger.append(dict(group_id=group_id, split=split, train_only_reasons=sorted(reasons),
                           review_ids=sorted({r['review_id'] for r in group_nodes if r.get('review_id')}),
                           admitted_asset_ids=sorted({r['asset_id'] for r in group_nodes if r.get('asset_id') in targets}),
                           node_count=len(members), duplicate_approval_inherited=False))
    result = []
    for asset, row in sorted(targets.items()):
        gid, split, reasons = assignments[asset]
        if row.get('split') in SPLITS and row['split'] != split:
            raise ValueError('Existing assignment would change')
        row.update(frozen_leakage_group=gid, split=split, train_only_reasons=reasons,
                   schema_version='shellfie.dataset.v2', dataset_role='expanded_reviewed' if asset in selected_ids else 'existing_frozen_train')
        result.append(row)
    return result, ledger


def prepare(state_path, inventory_path, source_root, output, anchor_manifest=None, anchor_root=None, reference_paths=()):
    if output.exists():
        raise ValueError('Output exists; choose a new version')
    state = load(state_path)
    if not state.get('box_species_review_queue_complete'):
        raise ValueError('Complete the box/species review first')
    inventory, coco = lines(inventory_path), load(state['native_annotations'])
    summary = load(state['summary'])
    if digest(Path(state['native_annotations'])) != summary['native_annotations_sha256']:
        raise ValueError('Current annotations checksum changed')
    selected, decisions = select_reviewed(inventory, coco, state)
    for row in selected:
        row['source_root'] = str(source_root.resolve(strict=True))
    anchors = lines(anchor_manifest) if anchor_manifest else []
    if anchors:
        ready = load(anchor_manifest.parent / 'readiness.json')
        if digest(anchor_manifest) != ready['frozen_manifest_sha256']:
            raise ValueError('Existing frozen anchor checksum changed')
        for row in anchors:
            row['source_root'] = str(anchor_root.resolve(strict=True))
    references = [r for path in reference_paths for r in lines(path)]
    duplicate_paths = [Path(p) for p in state['review_deduplication']['group_records']]
    edges = [(f"EXP-{v['target']:05}", f"EXP-{v['reference']:05}") for path in duplicate_paths for v in load(path).values()]
    frozen, groups = group_and_assign(inventory, selected, anchors, references, edges)
    output.mkdir(parents=True)
    save_lines(output / 'admission-decisions.jsonl', decisions)
    save_lines(output / 'frozen.jsonl', frozen)
    write_json(output / 'leakage-groups.json', groups)
    source_manifest_paths = [state_path, inventory_path, Path(state['native_annotations']), Path(state['summary']),
                             Path(state['excluded_records']), *duplicate_paths, *reference_paths]
    if anchor_manifest:
        source_manifest_paths.append(anchor_manifest)
    inputs = {str(p): digest(p) for p in source_manifest_paths}
    inputs[str(Path(__file__))] = digest(Path(__file__))
    counts = {s: Counter(o['species_id'] for r in frozen if r['split'] == s for o in r['objects']) for s in SPLITS}
    missing = {s: sorted(set(CLASSES) - set(counts[s])) for s in SPLITS}
    ready = dict(schema_version='shellfie.dataset-readiness.v2', images=len(frozen), objects=sum(len(r['objects']) for r in frozen),
                 expanded_admitted_images=len(selected), existing_frozen_training_images=len(anchors),
                 admission_decisions=dict(Counter(r['decision'] for r in decisions)),
                 hold_reason_counts=dict(Counter(reason for r in decisions if r['decision'].startswith('held') for reason in r['reasons'])),
                 images_per_split=dict(Counter(r['split'] for r in frozen)), species_per_split={s: dict(c) for s,c in counts.items()},
                 groups_per_split={s: len({r['frozen_leakage_group'] for r in frozen if r['split']==s}) for s in SPLITS},
                 missing_species_by_split=missing, expected_species_ids=sorted(CLASSES), source_manifests_sha256=inputs,
                 frozen_manifest_sha256=digest(output/'frozen.jsonl'), grouping_sha256=digest(output/'leakage-groups.json'),
                 source_checksums_verified=False, evaluation_ready=not any(missing[s] for s in ['validation','calibration','test']),
                 full_training_and_evaluation_ready=False, training_started=False, approved_for_release=False,
                 reviewed_non_crab_images=0, unknown_crab_objects=0, annotated_tracking_videos=0,
                 limitations=['Unknown capture groups restricted to training; no invented capture sessions',
                              'Source/observer and conservative near-hash links define groups, not perfect duplicate detection',
                              'Potential historical exposure is training-only; original model per-image membership remains unavailable',
                              'Partial source-group holdouts do not establish full eight-species coverage',
                              'No sealed-test inference, training, calibration or model promotion'])
    write_json(output / 'readiness.json', ready)
    write_json(output / 'class-map.json', dict(detector={'0':'crab'}, ordered_species_ids=sorted(CLASSES)))
    return ready


def export(frozen_directory, output, max_side=1280, crop_side=256, reuse_export=None):
    """Export only train/validation pixels; calibration/test stay sealed in manifest."""
    if output.exists():
        raise ValueError('Export exists; choose a new version')
    ready = load(frozen_directory / 'readiness.json')
    if digest(frozen_directory / 'frozen.jsonl') != ready['frozen_manifest_sha256']:
        raise ValueError('Frozen manifest checksum changed')
    records = lines(frozen_directory / 'frozen.jsonl')
    assignments = defaultdict(set)
    for row in records:
        assignments[row['frozen_leakage_group']].add(row['split'])
        if row.get('admission_status', 'admitted') != 'admitted' or row.get('verification_status') != 'reviewed' or row.get('training_rights') is not True:
            raise ValueError('Unadmitted or unreviewed export row')
    if any(len(s) != 1 for s in assignments.values()):
        raise ValueError('Leakage group crosses partitions')
    previous_images, previous_crops, previous_sources = {}, {}, {}
    reused = 0
    if reuse_export:
        old_report = load(reuse_export / 'export-summary.json')
        if (old_report['detector_max_side'], old_report['classifier_crop_side']) != (max_side,crop_side):
            raise ValueError('Reuse preprocessing differs')
        previous_images = {r['asset_id']:r for r in lines(reuse_export/'detection-manifest.jsonl')}
        previous_crops = {r['object_id']:r for r in lines(reuse_export/'crop-manifest.jsonl')}
        previous_sources = {r['asset_id']:r['sha256'] for r in lines(reuse_export/'verified-source-checksums.jsonl')}
    # Check every admitted source including sealed records without running models.
    checked = []
    for row in records:
        root = Path(row['source_root']).resolve(strict=True)
        source = (root / row['source']).resolve(strict=True)
        if not source.is_relative_to(root) or digest(source) != row['sha256']:
            raise ValueError('Source checksum/path changed')
        checked.append(dict(asset_id=row['asset_id'], sha256=row['sha256']))
    output.mkdir(parents=True)
    exports, crops = [], []
    def reuse_file(relative, sha):
        origin = (reuse_export / relative).resolve(strict=True)
        if not origin.is_relative_to(reuse_export.resolve()) or digest(origin) != sha:
            raise ValueError('Reusable artifact path/checksum changed')
        destination = output / relative
        destination.parent.mkdir(parents=True,exist_ok=True)
        try:
            os.link(origin,destination)
        except OSError:
            shutil.copyfile(origin,destination)
    for i, row in enumerate(records):
        if row['split'] not in {'train', 'validation'}:
            continue
        split = 'val' if row['split'] == 'validation' else 'train'
        prior = previous_images.get(row['asset_id'])
        prior_objects = [previous_crops.get(obj['object_id']) for obj in row['objects']]
        if prior and previous_sources.get(row['asset_id']) == row['sha256'] and prior['split'] == row['split'] and all(prior_objects):
            reusable = True
            for obj, old_crop in zip(row['objects'],prior_objects):
                x1,y1,x2,y2=obj['bbox_xyxy']
                expected = [math.floor(x1*row['width']),math.floor(y1*row['height']),math.ceil(x2*row['width']),math.ceil(y2*row['height'])]
                if old_crop['pixel_bounds'] != expected or old_crop['species_id'] != obj['species_id'] or old_crop['split'] != row['split'] or old_crop['source_sha256'] != row['sha256']:
                    reusable=False
            expected_labels=''.join(yolo_line(obj['bbox_xyxy'])+'\n' for obj in row['objects'])
            if reusable and (reuse_export/prior['label']).read_text(encoding='utf-8') == expected_labels:
                reuse_file(prior['image'],prior['image_sha256'])
                reuse_file(prior['label'],prior['label_sha256'])
                for crop in prior_objects:
                    reuse_file(crop['file'],crop['sha256'])
                    crops.append(crop)
                exports.append(prior)
                reused += 1
                continue
        with Image.open(Path(row['source_root']) / row['source']) as raw:
            image = ImageOps.exif_transpose(raw).convert('RGB')
        if image.size != (row['width'], row['height']):
            raise ValueError('EXIF-oriented dimensions changed')
        label_lines = []
        for obj in row['objects']:
            if obj['species_id'] not in CLASSES or obj['species_review_status'] not in {'user_reviewed', 'expert_reviewed'} or obj['box_review_status'] != 'reviewed':
                raise ValueError('Unreviewed export object')
            label_lines.append(yolo_line(obj['bbox_xyxy']))
            x1,y1,x2,y2 = obj['bbox_xyxy']
            bounds = (math.floor(x1*image.width), math.floor(y1*image.height), math.ceil(x2*image.width), math.ceil(y2*image.height))
            crop = ImageOps.pad(image.crop(bounds), (crop_side,crop_side), method=Image.Resampling.LANCZOS, color=(114,114,114))
            path = output / 'classification' / split / obj['species_id'] / (obj['object_id']+'.jpg')
            path.parent.mkdir(parents=True, exist_ok=True)
            crop.save(path, quality=95)
            crops.append(dict(asset_id=row['asset_id'], object_id=obj['object_id'], species_id=obj['species_id'], split=row['split'],
                              file=path.relative_to(output).as_posix(), sha256=digest(path), source_sha256=row['sha256'], pixel_bounds=bounds))
        target = output / 'detection/images' / split / (row['asset_id']+'.jpg')
        label = output / 'detection/labels' / split / (row['asset_id']+'.txt')
        target.parent.mkdir(parents=True,exist_ok=True)
        label.parent.mkdir(parents=True,exist_ok=True)
        image.thumbnail((max_side,max_side), Image.Resampling.LANCZOS)
        image.save(target, quality=92)
        label.write_text(''.join(s+'\n' for s in label_lines),encoding='utf-8')
        exports.append(dict(asset_id=row['asset_id'],split=row['split'],objects=len(label_lines),image=target.relative_to(output).as_posix(),
                            label=label.relative_to(output).as_posix(),image_sha256=digest(target),label_sha256=digest(label)))
        if (i+1)%250==0:
            print(f'Prepared {i+1}/{len(records)} admitted images',flush=True)
    save_lines(output / 'detection-manifest.jsonl',exports)
    save_lines(output / 'crop-manifest.jsonl',crops)
    save_lines(output / 'verified-source-checksums.jsonl',checked)
    result = dict(images=len(exports),objects=len(crops),images_per_split=dict(Counter(r['split'] for r in exports)),
                  crop_species_counts=dict(Counter(r['species_id'] for r in crops)), frozen_manifest_sha256=ready['frozen_manifest_sha256'],
                  detector_classes={'0':'crab'},ordered_species_ids=sorted(CLASSES),detector_max_side=max_side,classifier_crop_side=crop_side,
                  classifier_preprocessing='EXIF transpose RGB; approved box floor/ceil; square aspect-preserving pad 114; JPEG95',
                  calibrated=False,training_started=False,training_config_available=False,source_checksums_verified=len(checked),
                  blockers=['Full eight-species independent validation/calibration/test coverage required before candidate selection',
                            'Reviewed hard negatives, unknown species and annotated tracking clips remain absent'],
                  sealed_partition_pixels_exported=False,
                  reused_unchanged_images=reused, reuse_export=str(reuse_export) if reuse_export else None,
                  note='No runnable training configuration emitted until validation/admission gates are satisfied; existing frozen shard preserved')
    write_json(output / 'export-summary.json',result)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('prepare')
    for name in ['state','inventory','source_root','output']:
        p.add_argument(name,type=Path)
    p.add_argument('--anchor-manifest',type=Path)
    p.add_argument('--anchor-root',type=Path)
    p.add_argument('--reference',action='append',type=Path,default=[])
    p=sub.add_parser('export')
    p.add_argument('frozen_directory',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--reuse-export',type=Path)
    args=parser.parse_args()
    if args.command=='prepare':
        report=prepare(args.state,args.inventory,args.source_root,args.output,args.anchor_manifest,args.anchor_root,args.reference)
    else:
        report=export(args.frozen_directory,args.output,reuse_export=args.reuse_export)
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()

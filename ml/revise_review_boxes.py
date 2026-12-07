"""Apply explicit visual box drafts to a new, unapproved COCO revision."""
import argparse
from collections import Counter
import copy
import hashlib
import json
import math
from pathlib import Path


def revise_partial(packet, annotations, corrections, output):
    """Replace selected images' boxes without approving species or untouched boxes."""
    if output.exists():
        raise ValueError('Output exists; use a new revision directory')
    document = json.loads(corrections.read_text(encoding='utf-8'))
    source_hash = hashlib.sha256(annotations.read_bytes()).hexdigest()
    if document.get('source_annotations_sha256') != source_hash:
        raise ValueError('Source annotations checksum mismatch')
    mapping = [json.loads(s) for s in (packet / 'image-mapping.jsonl').read_text(encoding='utf-8').splitlines() if s.strip()]
    patches = document['corrections']
    by_asset = {r['asset_id']: (i+1, r) for i, r in enumerate(mapping)}
    if not patches or len({p['asset_id'] for p in patches}) != len(patches) or any(p['asset_id'] not in by_asset for p in patches):
        raise ValueError('Partial corrections require unique known packet images')
    coco = json.loads(annotations.read_text(encoding='utf-8'))
    names = {r['file_name']: r for r in coco['images']}
    original = copy.deepcopy(coco['annotations'])
    next_id = max((a['id'] for a in original), default=0) + 1
    changed_images, new, changes = set(), [], []
    for patch in patches:
        number, row = by_asset[patch['asset_id']]
        image = names[row['file_name']]
        if patch['number'] != number or image['width'] != row['width'] or image['height'] != row['height']:
            raise ValueError('Correction number or dimensions differ from packet')
        path = (packet / 'images' / row['file_name']).resolve()
        if not path.is_relative_to((packet / 'images').resolve()) or patch['prepared_sha256'] != row['prepared_sha256'] or hashlib.sha256(path.read_bytes()).hexdigest() != row['prepared_sha256']:
            raise ValueError('Prepared image checksum/path differs from correction reference')
        boxes = patch['boxes_xyxy']
        if not boxes:
            raise ValueError('Empty patches must not silently create negative images')
        previous = [a for a in original if a['image_id'] == image['id']]
        known_labels = {a.get('attributes', {}).get('species_id') for a in previous} - {None, 'unknown'}
        if known_labels and (len(previous) != 1 or len(boxes) != 1):
            raise ValueError('Multiple known object labels require object-specific corrections')
        for bounds in boxes:
            if len(bounds) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in bounds):
                raise ValueError('Invalid normalized correction box')
            left, top, right, bottom = bounds
            if not 0 <= left < right <= 1 or not 0 <= top < bottom <= 1:
                raise ValueError('Correction must fit in normalized image bounds')
            x1, y1 = math.floor(left * row['width']), math.floor(top * row['height'])
            x2, y2 = math.ceil(right * row['width']), math.ceil(bottom * row['height'])
            attributes = copy.deepcopy(previous[0].get('attributes', {})) if known_labels else dict(species_id='unknown', species_review_status='unreviewed')
            attributes.update(species_hint=row.get('species_hint'), box_source='assistant_visual_draft',
                              box_review_status='pending', replaces_annotation_ids=[a['id'] for a in previous],
                              correction_event_id=document['event_id'], admission_flags=patch.get('admission_flags', []))
            new.append(dict(id=next_id, image_id=image['id'], category_id=1,
                            bbox=[x1,y1,x2-x1,y2-y1], area=(x2-x1)*(y2-y1),
                            iscrowd=0, segmentation=[], attributes=attributes))
            next_id += 1
        changed_images.add(image['id'])
        changes.append(dict(number=number,asset_id=row['asset_id'],previous_boxes=len(previous),proposed_boxes=len(boxes),
                            action='add_missing' if not previous else 'replace_boxes',
                            admission_flags=patch.get('admission_flags',[]),box_review_status='pending'))
    untouched = [a for a in original if a['image_id'] not in changed_images]
    coco['annotations'] = untouched + new
    coco['info'].update(description='Partial visual corrections; species and box review pending',training_ready=False,approved_for_release=False)
    covered = {a['image_id'] for a in coco['annotations']}
    missing = [row['asset_id'] for row in mapping if names[row['file_name']]['id'] not in covered]
    coco['info']['draft_missing_box_asset_ids'] = missing
    if 'pending_missing_box_asset_ids' in coco['info']:
        coco['info']['pending_missing_box_asset_ids'] = missing
    output.mkdir(parents=True)
    path = output / 'annotations.json'
    path.write_text(json.dumps(coco,indent=2),encoding='utf-8')
    report = dict(revision='partial-box-corrections-v1',images=len(mapping),changed_images=len(changes),
                  previous_boxes=len(original),proposed_boxes=len(coco['annotations']),unchanged_annotations=len(untouched),
                  actions=dict(Counter(c['action'] for c in changes)),source_annotations_sha256=source_hash,
                  corrections_sha256=hashlib.sha256(corrections.read_bytes()).hexdigest(),
                  annotations_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),human_box_reviews=0,
                  training_ready=False,approved_for_release=False)
    (output/'changes.json').write_text(json.dumps(changes,indent=2),encoding='utf-8')
    (output/'summary.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report


def revise(packet, annotations, corrections, output):
    if output.exists():
        raise ValueError('Output exists; use a new revision directory')
    mapping = [json.loads(line) for line in (packet / 'image-mapping.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    patches = json.loads(corrections.read_text(encoding='utf-8'))['corrections']
    by_asset = {row['asset_id']: row for row in mapping}
    if len(patches) != len(by_asset) or {p['asset_id'] for p in patches} != set(by_asset):
        raise ValueError('Corrections must cover each packet image exactly once')
    coco = json.loads(annotations.read_text(encoding='utf-8'))
    images = {row['id']: row for row in coco['images']}
    names = {row['file_name']: row for row in coco['images']}
    if len(names) != len(mapping) or len(images) != len(mapping):
        raise ValueError('COCO image inventory does not match packet')
    old = copy.deepcopy(coco['annotations'])
    original_counts = Counter(row['image_id'] for row in old)
    new_annotations, changes = [], []
    for patch in patches:
        row = by_asset[patch['asset_id']]
        path = (packet / 'images' / row['file_name']).resolve()
        if not path.is_relative_to((packet / 'images').resolve()):
            raise ValueError('Unsafe prepared image path')
        if (patch['prepared_sha256'] != row['prepared_sha256']
                or hashlib.sha256(path.read_bytes()).hexdigest() != row['prepared_sha256']):
            raise ValueError('Prepared image checksum differs from correction reference')
        image = names.get(row['file_name'])
        if image is None or (image['width'], image['height']) != (row['width'], row['height']):
            raise ValueError('COCO dimensions/filename differ from correction reference')
        box = patch['bbox_xyxy']
        if len(box) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in box):
            raise ValueError('Invalid normalized correction box')
        left, top, right, bottom = box
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise ValueError('Correction must fit in normalized image bounds')
        x1, y1 = math.floor(left * row['width']), math.floor(top * row['height'])
        x2, y2 = math.ceil(right * row['width']), math.ceil(bottom * row['height'])
        width, height = x2 - x1, y2 - y1
        previous = [a for a in old if a['image_id'] == image['id']]
        species = patch['species_id']
        previous_labels = {a.get('attributes', {}).get('species_id') for a in previous}
        if previous_labels - {None, 'unknown', species}:
            raise ValueError('Correction would change an existing species label')
        new_annotations.append(dict(id=len(new_annotations) + 1, image_id=image['id'], category_id=1,
                                    bbox=[x1, y1, width, height], area=width * height, iscrowd=0, segmentation=[],
                                    attributes=dict(species_id=species, species_review_status='unreviewed',
                                                    species_label_source='user_chat', user_species_confirmed=True,
                                                    box_source='assistant_visual_draft', box_review_status='pending',
                                                    replaces_annotation_ids=[a['id'] for a in previous])))
        changes.append(dict(number=patch['number'], asset_id=row['asset_id'],
                            previous_boxes=original_counts[image['id']], proposed_boxes=1,
                            bbox_xyxy=[x1 / row['width'], y1 / row['height'], x2 / row['width'], y2 / row['height']],
                            action='add_missing' if not previous else 'replace_duplicate' if len(previous) > 1 else 'adjust_extent',
                            box_review_status='pending'))
    coco['annotations'] = new_annotations
    coco['info'].update(description='Proposed full-visible-crab box revisions; pending human extent review',
                        training_ready=False, approved_for_release=False,
                        previous_missing_box_asset_ids=coco['info'].pop('pending_missing_box_asset_ids', []),
                        draft_missing_box_asset_ids=[])
    output.mkdir(parents=True)
    path = output / 'annotations.json'
    path.write_text(json.dumps(coco, indent=2), encoding='utf-8')
    summary = dict(revision='box-corrections-v1', images=len(mapping), previous_boxes=len(old),
                   proposed_boxes=len(new_annotations), actions=dict(Counter(r['action'] for r in changes)),
                   source_annotations_sha256=hashlib.sha256(annotations.read_bytes()).hexdigest(),
                   corrections_sha256=hashlib.sha256(corrections.read_bytes()).hexdigest(),
                   annotations_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                   human_box_reviews=0, training_ready=False,
                   note='Visual drafts based on contact sheets, not pixel-perfect ground truth; human approval required')
    (output / 'changes.json').write_text(json.dumps(changes, indent=2), encoding='utf-8')
    (output / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packet', type=Path)
    parser.add_argument('annotations', type=Path)
    parser.add_argument('corrections', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--partial', action='store_true', help='Replace only selected images; preserve unknown species and untouched annotations')
    args = parser.parse_args()
    function = revise_partial if args.partial else revise
    print(json.dumps(function(args.packet, args.annotations, args.corrections, args.output), indent=2))

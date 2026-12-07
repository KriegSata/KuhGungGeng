"""Collect explicitly reviewed CVAT COCO boxes plus provenance; never train."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

from backend.classifier_catalog import CLASSES


def known_grouping(packet):
    """Retain explicit session constraints even if an exchange tool omits them."""
    result = {}
    for path in (packet / 'grouping-constraints.json', packet / 'chat-review/grouping-constraints.json'):
        if not path.exists():
            continue
        constraint = json.loads(path.read_text(encoding='utf-8'))
        values = {key: constraint[key] for key in ('capture_session_id', 'observation_group', 'leakage_group')
                  if constraint.get(key)}
        for asset in constraint['assets']:
            previous = result.get(asset['asset_id'])
            current = dict(values, source_sha256=asset['sha256'])
            if previous and previous != current:
                raise ValueError('Conflicting packet grouping constraints')
            result[asset['asset_id']] = current
    return result


def collect(packet, coco_path, review_csv, output):
    if output.exists():
        raise ValueError('Output exists; choose a new reviewed-data version')
    mapping = [json.loads(line) for line in (packet / 'image-mapping.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    by_name = {row['file_name']: row for row in mapping}
    constraints = known_grouping(packet)
    if len(by_name) != len(mapping):
        raise ValueError('Duplicate packet filenames')
    with review_csv.open(encoding='utf-8-sig', newline='') as file:
        reviews = list(csv.DictReader(file))
    by_asset = {row['asset_id']: row for row in reviews}
    if len(by_asset) != len(reviews) or set(by_asset) != {row['asset_id'] for row in mapping}:
        raise ValueError('Review CSV must contain each packet asset exactly once')
    coco = json.loads(coco_path.read_text(encoding='utf-8'))
    categories = {row['id']: row['name'] for row in coco['categories']}
    images, used_names, image_metadata = {}, set(), {}
    for image in coco['images']:
        name = Path(image['file_name']).name
        if name not in by_name or name in used_names or image['id'] in images:
            raise ValueError('COCO images do not match packet exactly')
        row = by_name[name]
        if (image['width'], image['height']) != (row['width'], row['height']):
            raise ValueError('COCO image dimensions changed')
        media = packet / 'images' / name
        if hashlib.sha256(media.read_bytes()).hexdigest() != row['prepared_sha256']:
            raise ValueError('Packet image checksum changed')
        images[image['id']] = row
        image_metadata[image['id']] = image
        used_names.add(name)
    if used_names != set(by_name):
        raise ValueError('COCO export omits packet images, including potential negatives')
    objects, annotation_ids = {key: [] for key in images}, set()
    for annotation in coco['annotations']:
        image_id = annotation['image_id']
        if image_id not in images or categories.get(annotation['category_id']) != 'crab':
            raise ValueError('Unknown image or non-crab category in reviewed annotation')
        if annotation['id'] in annotation_ids:
            raise ValueError('Duplicate annotation ID')
        annotation_ids.add(annotation['id'])
        row = images[image_id]
        box = annotation['bbox']
        if len(box) != 4 or not all(math.isfinite(v) for v in box):
            raise ValueError('Invalid reviewed bbox')
        x, y, width, height = box
        if not (x >= 0 and y >= 0 and width > 0 and height > 0
                and x + width <= row['width'] and y + height <= row['height']):
            raise ValueError('Reviewed bbox is outside image')
        attrs = annotation.get('attributes', {})
        species = attrs.get('species_id', 'unknown')
        status = attrs.get('species_review_status', 'unreviewed')
        if species not in {'unknown', *CLASSES} or status not in {'unreviewed', 'uncertain', 'user_reviewed', 'expert_reviewed'}:
            raise ValueError('Unknown species ID or species review status')
        if attrs.get('box_review_status') == 'pending':
            raise ValueError('Proposed box still needs explicit extent review')
        objects[image_id].append(dict(object_id=f"{row['asset_id']}-object-{annotation['id']}",
                                      bbox_xyxy=[x / row['width'], y / row['height'],
                                                 (x + width) / row['width'], (y + height) / row['height']],
                                      species_id=species if species != 'unknown' and status in {'user_reviewed', 'expert_reviewed'} else None,
                                      species_hint=species if species != 'unknown' else None,
                                      species_review_status=status,
                                      species_label_source=attrs.get('species_label_source'),
                                      box_review_status=attrs.get('box_review_status', 'reviewed_via_image_csv'),
                                      box_review_event_id=attrs.get('box_review_event_id'),
                                      occluded=attrs.get('occluded'), truncated=attrs.get('truncated')))
    records = []
    for image_id, row in images.items():
        review = by_asset[row['asset_id']]
        grouping = {}
        constraint = constraints.get(row['asset_id'], {})
        if constraint and constraint['source_sha256'] != row['source_sha256']:
            raise ValueError('Grouping constraint source checksum differs from packet')
        for field in ('capture_session_id', 'observation_group', 'leakage_group'):
            csv_value = review.get(field, '').strip()
            image_value = image_metadata[image_id].get(field)
            if csv_value and image_value and csv_value != image_value:
                raise ValueError(f'Conflicting {field} in COCO and review CSV')
            value = csv_value or image_value
            expected = constraint.get(field)
            if expected and value and expected != value:
                raise ValueError(f'Conflicting {field} against confirmed session constraint')
            value = expected or value
            if value:
                grouping[field] = value
        if grouping.get('capture_session_id') and not grouping.get('observation_group'):
            grouping['observation_group'] = grouping['capture_session_id']
        if review['review_status'].strip() != 'reviewed' or not review['reviewer'].strip():
            raise ValueError('Every image needs explicit completed review and reviewer')
        presence = review['crab_presence'].strip().lower()
        if presence not in {'true', 'false'}:
            raise ValueError('Reviewed crab_presence must be true or false')
        if (presence == 'true') != bool(objects[image_id]):
            raise ValueError('Reviewed crab presence conflicts with reviewed box count')
        rights = review['training_rights'].strip().lower()
        if rights not in {'', 'true', 'false'}:
            raise ValueError('training_rights must be blank, true or false')
        records.append(dict(schema_version='shellfie.review.v1', asset_id=row['asset_id'],
                            **grouping,
                            source=row['source'], sha256=row['source_sha256'],
                            aliases=row['aliases'], split='unassigned', crab_presence=presence == 'true',
                            verification_status='reviewed', reviewer=review['reviewer'].strip(),
                            source_url=review['source_url'].strip() or None,
                            creator=review['creator'].strip() or None, license=review['license'].strip() or None,
                            training_rights=None if not rights else rights == 'true',
                            provenance_event_id=image_metadata[image_id].get('provenance_event_id'),
                            notes=review['notes'], objects=objects[image_id], training_ready=False))
    output.mkdir(parents=True)
    manifest = output / 'reviewed.jsonl'
    manifest.write_text(''.join(json.dumps(row) + '\n' for row in records), encoding='utf-8')
    report = dict(images=len(records), objects=sum(len(r['objects']) for r in records),
                  reviewed_manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
                  input_coco_sha256=hashlib.sha256(coco_path.read_bytes()).hexdigest(),
                  input_review_csv_sha256=hashlib.sha256(review_csv.read_bytes()).hexdigest(),
                  training_ready=False, approved_for_release=False,
                  next_gate='Audit reviewer expertise, provenance, rights and leakage before frozen split/training export')
    (output / 'summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packet', type=Path)
    parser.add_argument('coco', type=Path)
    parser.add_argument('review_csv', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(collect(args.packet, args.coco, args.review_csv, args.output), indent=2))


if __name__ == '__main__':
    main()

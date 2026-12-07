"""Stage local, unreviewed CVAT image tasks from a checksummed inventory."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import zipfile

from PIL import Image, ImageOps

from backend.classifier_catalog import CLASSES


def read_inventory(directory, source_root=None):
    summary = json.loads((directory / 'summary.json').read_text(encoding='utf-8'))
    manifest = directory / 'inventory.jsonl'
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != summary['manifest_sha256']:
        raise ValueError('Inventory checksum mismatch')
    root = (source_root or Path(summary['source_root'])).resolve(strict=True)
    rows = [json.loads(line) for line in manifest.read_text(encoding='utf-8').splitlines() if line.strip()]
    representatives = {}
    for row in rows:
        if row['validation_status'] != 'valid':
            continue
        path = (root / row['source']).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('Inventory image is missing or outside the source root')
        if hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError(f"Source checksum changed: {row['source']}")
        key = row['canonical_rgb_sha256']
        if key not in representatives:
            representatives[key] = dict(row, aliases=[])
        representatives[key]['aliases'].append(dict(asset_id=row['asset_id'], source=row['source'], sha256=row['sha256']))
    return root, list(representatives.values()), summary


def draft_detector():
    # No downloads, automatic installation, training or changes to active models.
    os.environ['YOLO_OFFLINE'] = 'true'
    os.environ['YOLO_AUTOINSTALL'] = 'false'
    from backend.crab_guard import CONFIG, LocalCrabDetector
    config = json.loads(CONFIG.read_text(encoding='utf-8'))
    detector = LocalCrabDetector(config)
    confidence = config['proposal_confidence']

    def propose(image):
        boxes = detector.predict(source=image, imgsz=config['proposal_image_size'],
                                 device=detector.device, conf=confidence, verbose=False)[0].boxes
        if boxes is None:
            return []
        return [(list(map(float, box)), float(score))
                for box, score in zip(boxes.xyxy.tolist(), boxes.conf.tolist(), strict=True)]

    checkpoint = CONFIG.parent / 'models/yoloe-26m-seg.pt'
    prompts = CONFIG.parent / 'crab-prompts.npz'
    return propose, dict(checkpoint_sha256=hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
                         prompts_sha256=hashlib.sha256(prompts.read_bytes()).hexdigest(),
                         configuration=config, device=detector.device,
                         note='Raw detector proposals only; no crop verification or species classification')


def stage(directory, output, source_root=None, proposer=None, model_metadata=None):
    root, rows, summary = read_inventory(directory, source_root)
    if not rows:
        raise ValueError('No usable images in inventory')
    if output.resolve().is_relative_to(root):
        raise ValueError('Output must be outside the source image directory')
    if output.exists():
        raise ValueError('Output exists; choose a new versioned packet')
    output.mkdir(parents=True)
    media = output / 'images'
    media.mkdir()
    coco = dict(info=dict(description='UNREVIEWED Shellfie draft crab boxes'),
                images=[], annotations=[], categories=[dict(id=1, name='crab', supercategory='crustacean')])
    mapping = []
    for image_id, row in enumerate(rows, 1):
        with Image.open(root / row['source']) as original:
            image = ImageOps.exif_transpose(original).convert('RGB')
            image.load()
        if (image.width, image.height) != (row['width'], row['height']):
            raise ValueError('Inventory dimensions do not match displayed image')
        filename = row['asset_id'] + '.png'
        path = media / filename
        image.save(path)
        coco['images'].append(dict(id=image_id, file_name=filename, width=image.width, height=image.height))
        mapping.append(dict(image_id=image_id, asset_id=row['asset_id'], file_name=filename,
                            source=row['source'], source_sha256=row['sha256'],
                            prepared_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                            width=image.width, height=image.height, aliases=row['aliases'],
                            species_hint=row.get('species_hint'), review_id=row.get('review_id'),
                            near_duplicate_candidate_group=row.get('near_duplicate_candidate_group')))
        for bounds, score in proposer(image) if proposer else []:
            if len(bounds) != 4 or not all(math.isfinite(v) for v in [*bounds, score]) or not 0 <= score <= 1:
                raise ValueError('Invalid detector draft')
            left, top, right, bottom = bounds
            left, top = max(0, left), max(0, top)
            right, bottom = min(image.width, right), min(image.height, bottom)
            if left >= right or top >= bottom:
                continue
            width, height = right - left, bottom - top
            coco['annotations'].append(dict(id=len(coco['annotations']) + 1, image_id=image_id,
                                            category_id=1, bbox=[left, top, width, height],
                                            area=width * height, iscrowd=0, segmentation=[], score=score,
                                            attributes=dict(species_id='unknown', species_review_status='unreviewed')))
        print(f'Staged {image_id}/{len(rows)}', flush=True)
    (output / 'image-mapping.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in mapping), encoding='utf-8')
    (output / 'draft-coco.json').write_text(json.dumps(coco, indent=2), encoding='utf-8')
    fields = ['asset_id', 'crab_presence', 'review_status', 'reviewer', 'source_url', 'creator', 'license', 'training_rights', 'notes']
    with (output / 'review.csv').open('w', encoding='utf-8', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(dict(asset_id=row['asset_id'], review_status='unreviewed') for row in mapping)
    # CVAT task label schema. COCO class IDs are unrelated to trained species ordering.
    labels = [dict(name='crab', attributes=[
        dict(name='species_id', input_type='select', mutable=True, default_value='unknown', values=['unknown', *sorted(CLASSES)]),
        dict(name='species_review_status', input_type='select', mutable=True, default_value='unreviewed',
             values=['unreviewed', 'uncertain', 'user_reviewed', 'expert_reviewed']),
    ])]
    (output / 'cvat-labels.json').write_text(json.dumps(labels, indent=2), encoding='utf-8')
    with zipfile.ZipFile(output / 'images.zip', 'w', zipfile.ZIP_STORED) as archive:
        for row in mapping:
            archive.write(media / row['file_name'], row['file_name'])
    with zipfile.ZipFile(output / 'draft-annotations.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.write(output / 'draft-coco.json', 'annotations/instances_default.json')
    report = dict(schema_version='shellfie.review.v1', state='awaiting_human_review',
                  inventory_manifest_sha256=summary['manifest_sha256'], source_images=summary['images'],
                  task_images=len(mapping), draft_boxes=len(coco['annotations']),
                  model=model_metadata, reviewed_images=0, training_ready=False,
                  limitations=['No server task was created; packet is local',
                               'Drafts may miss crabs or include non-crabs; inspect every image',
                               'Empty drafts are not reviewed negatives', 'Species and provenance require human review'])
    (output / 'packet-summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inventory', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--source-root', type=Path)
    parser.add_argument('--draft-boxes', action='store_true', help='Use the existing local YOLOE model for unreviewed boxes')
    args = parser.parse_args()
    proposer, metadata = draft_detector() if args.draft_boxes else (None, None)
    print(json.dumps(stage(args.inventory, args.output, args.source_root, proposer, metadata), indent=2))


if __name__ == '__main__':
    main()

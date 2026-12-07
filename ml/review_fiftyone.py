"""Load a local review packet into an optional FiftyOne environment. No upload."""
import argparse
import hashlib
import json
from pathlib import Path


def load_packet(packet, dataset_name):
    import fiftyone as fo

    if fo.dataset_exists(dataset_name):
        raise ValueError('Dataset exists; choose a new name to preserve review work')
    mappings = [json.loads(line) for line in (packet / 'image-mapping.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    coco = json.loads((packet / 'draft-coco.json').read_text(encoding='utf-8'))
    samples = []
    for row in mappings:
        path = (packet / 'images' / row['file_name']).resolve()
        if not path.is_relative_to((packet / 'images').resolve()):
            raise ValueError('Packet image escapes media directory')
        if hashlib.sha256(path.read_bytes()).hexdigest() != row['prepared_sha256']:
            raise ValueError('Prepared image checksum mismatch')
        labels = []
        for item in coco['annotations']:
            if item['image_id'] != row['image_id']:
                continue
            x, y, width, height = item['bbox']
            labels.append(fo.Detection(label='crab', confidence=item['score'],
                                       bounding_box=[x / row['width'], y / row['height'], width / row['width'], height / row['height']],
                                       species_id='unknown', species_review_status='unreviewed'))
        sample = fo.Sample(filepath=str(path), tags=['unreviewed', 'new-photos-v1'])
        sample['asset_id'] = row['asset_id']
        sample['source_sha256'] = row['source_sha256']
        sample['review_status'] = 'unreviewed'
        sample['draft_crabs'] = fo.Detections(detections=labels)
        samples.append(sample)
    dataset = fo.Dataset(name=dataset_name, persistent=True)
    dataset.add_samples(samples)
    return dataset


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packet', type=Path)
    parser.add_argument('--dataset', required=True)
    parser.add_argument('--launch', action='store_true')
    args = parser.parse_args()
    dataset = load_packet(args.packet, args.dataset)
    print(f'Created local dataset {dataset.name}: {len(dataset)} samples; all unreviewed')
    if args.launch:
        import fiftyone as fo
        session = fo.launch_app(dataset, address='127.0.0.1')
        session.wait()


if __name__ == '__main__':
    main()

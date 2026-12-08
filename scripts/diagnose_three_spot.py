"""Replay a labeled local three-spot image through both live profiles.

Diagnostic only: repeated/altered stills do not establish multi-angle accuracy.
No training or runtime settings are changed.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError('Use a fresh output file to preserve previous results')
    os.environ.setdefault('YOLO_CONFIG_DIR', str(ROOT / '.cache/model-check'))
    os.environ['YOLO_OFFLINE'] = 'true'
    os.environ['YOLO_AUTOINSTALL'] = 'false'
    from scripts.live_trial_server import allow_loopback
    sys.addaudithook(allow_loopback)
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps
    from backend.classifier import ExperimentalClassifier
    from backend.classifier_catalog import CLASSES
    from backend.crab_guard import LocalCrabDetector
    from backend.live_pipeline import LiveModelAdapter, LivePipeline

    with Image.open(args.image) as source:
        image = ImageOps.exif_transpose(source).convert('RGB')
    image.thumbnail((960, 960))
    obscured = image.copy()
    # A generic central occlusion, not an assertion about anatomical spot positions.
    ImageDraw.Draw(obscured).rectangle((image.width*.4, image.height*.4,
                                       image.width*.6, image.height*.6), fill=(114, 114, 114))
    variants = {'original': image,
                'rotation_30': image.rotate(30, expand=True, fillcolor=(114, 114, 114)),
                'rotation_90': image.rotate(90, expand=True, fillcolor=(114, 114, 114)),
                'dimmer': ImageEnhance.Brightness(image).enhance(.7),
                'blurred': image.filter(ImageFilter.GaussianBlur(4)),
                'central_occlusion': obscured}
    manifest = json.loads((ROOT / 'models/runtime-assets.json').read_text())
    report = dict(image=str(args.image.resolve()), sha256=hashlib.sha256(args.image.read_bytes()).hexdigest(),
                  expected_species='portunus-sanguinolentus',
                  limitations=['User/source label; not independently verified.',
                               'One correlated still; rotations do not simulate new viewpoints.',
                               'No training, tuning or independent accuracy estimate.'], profiles={})
    for profile, config in manifest['profiles'].items():
        options = {}
        if config['detector']:
            options['detector_checkpoint'] = str(ROOT / manifest['assets'][config['detector']]['path'])
        else:
            path = ROOT / 'crab-annotator/config.json'
            options['detector'] = LocalCrabDetector(json.loads(path.read_text()), path)
            options['detector'].device = 'cpu'
        classifier = ExperimentalClassifier(str(ROOT / manifest['assets'][config['classifier']]['path']),
                                            set(CLASSES), **options)
        adapter = LiveModelAdapter(classifier)
        pipeline = LivePipeline()
        results = {}
        for condition, frame in variants.items():
            records = [pipeline.process('three-spot-diagnostic', condition, seq, seq*250., frame,
                       adapter, {key: value[1] for key, value in CLASSES.items()}) for seq in range(3)]
            results[condition] = records
            print(profile, condition, json.dumps({'counts': records[-1]['counts'],
                  'reason': records[-1]['reason'], 'subjects': [
                      {key: subject[key] for key in ('decision', 'reason', 'species_id')}
                      for subject in records[-1]['subjects']]}), flush=True)
        report['profiles'][profile] = dict(model=adapter.metadata(), results=results)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()

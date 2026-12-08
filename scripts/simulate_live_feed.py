"""Replay historical QA photos as simulated camera sequences; never train/tune."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists():
        raise RuntimeError('Use a fresh output directory to preserve previous results')
    out.mkdir(parents=True)
    (out / 'images').mkdir()
    cases = [json.loads(line) for line in (ROOT / 'tests/crab-regression-photos.jsonl').read_text().splitlines()]

    def fetch(case):
        path = out / 'images' / (case['sha256'] + '.image')
        try:
            request = urllib.request.Request(case['photo'], headers={'User-Agent': 'Shellfie-regression-test/1.0'})
            with urllib.request.urlopen(request, timeout=25) as response:
                content = response.read(20 * 1024 * 1024)
            if hashlib.sha256(content).hexdigest() != case['sha256']:
                raise ValueError('Source checksum changed')
            path.write_bytes(content)
            return {**case, 'path': str(path)}
        except Exception as error:
            return {**case, 'acquisition_error': str(error)}

    with ThreadPoolExecutor(max_workers=4) as pool:
        sources = list(pool.map(fetch, cases))
    (out / 'sources.json').write_text(json.dumps(sources, indent=2))
    if not any('path' in case for case in sources):
        raise RuntimeError('No QA images acquired; see sources.json')
    os.environ['YOLO_CONFIG_DIR'] = str(ROOT / '.cache/simulation-ultralytics')
    os.environ['YOLO_OFFLINE'] = 'true'
    os.environ['YOLO_AUTOINSTALL'] = 'false'
    from scripts.live_trial_server import allow_loopback
    sys.addaudithook(allow_loopback)
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    import numpy as np
    from backend.classifier import ExperimentalClassifier
    from backend.classifier_catalog import CLASSES
    from backend.crab_guard import LocalCrabDetector
    from backend.live_pipeline import LiveModelAdapter, LivePipeline

    manifest = json.loads((ROOT / 'models/runtime-assets.json').read_text())
    report = {'kind': 'historical-regression-simulated-camera',
              'limitations': ['Source labels are historical assertions, not fresh human verification.',
                              'Transformed still photos are correlated simulated frames, not real video.',
                              'No independent accuracy, unseen-angle performance or browser/camera latency established.',
                              'No training, threshold tuning or sealed test data used.'], 'profiles': {}}
    for profile, config in manifest['profiles'].items():
        options = {}
        if config['detector']:
            options['detector_checkpoint'] = str(ROOT / manifest['assets'][config['detector']]['path'])
        else:
            config_path = ROOT / 'crab-annotator/config.json'
            options['detector'] = LocalCrabDetector(json.loads(config_path.read_text()), config_path)
            options['detector'].device = 'cpu'
        classifier = ExperimentalClassifier(str(ROOT / manifest['assets'][config['classifier']]['path']), set(CLASSES), **options)
        adapter = LiveModelAdapter(classifier)
        pipeline = LivePipeline()
        outputs, times = [], []
        for case_index, case in enumerate(sources):
            if 'path' not in case:
                continue
            with Image.open(case['path']) as source:
                image = ImageOps.exif_transpose(source).convert('RGB')
            image.thumbnail((960, 960))
            # Three still frames allow temporal confirmation, then small motion,
            # exposure and blur probes, then disappearance to test stale labels.
            frames = [('steady', image)] * 3 + [
                ('small_rotation', image.rotate(7, resample=Image.Resampling.BICUBIC)),
                ('dimmer', ImageEnhance.Brightness(image).enhance(.7)),
                ('blurred', image.filter(ImageFilter.GaussianBlur(4))),
                ('empty', Image.new('RGB', image.size, (114, 114, 114)))]
            named, wrong, boxes = set(), set(), 0
            records = []
            for seq, (condition, frame) in enumerate(frames):
                result = pipeline.process('simulation', str(case_index), seq, seq*250., frame, adapter,
                                          {key: value[1] for key, value in CLASSES.items()})
                records.append({'condition': condition, **result})
                times.append(result['timings_ms']['server_total'])
                boxes += bool(result['subjects'])
                for subject in result['subjects']:
                    identity = subject['species_id']
                    if identity:
                        named.add(identity)
                        if case['expected'] != identity or condition == 'empty':
                            wrong.add(identity)
            row = dict(label=case['label'], expected=case['expected'], frames=len(frames), frames_with_boxes=boxes,
                       named=sorted(named), wrong_named=sorted(wrong),
                       empty_frame_subjects=len(records[-1]['subjects']), records=records)
            outputs.append(row)
            print(f'{profile}: {case["label"]}: boxes={boxes}/7 names={sorted(named)} wrong={sorted(wrong)}', flush=True)
        summary = dict(cases=len(outputs), frames=len(times), cases_with_names=sum(bool(r['named']) for r in outputs),
                       cases_with_wrong_names=sum(bool(r['wrong_named']) for r in outputs),
                       empty_frames_with_subjects=sum(bool(r['empty_frame_subjects']) for r in outputs),
                       median_server_ms=float(np.median(times)), p95_server_ms=float(np.percentile(times, 95)))
        report['profiles'][profile] = {'summary': summary, 'cases': outputs}
        (out / 'report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps({key: value['summary'] for key, value in report['profiles'].items()}, indent=2))


if __name__ == '__main__':
    main()

"""Start an isolated offline GPU trial, replay development photos, optionally keep serving."""
import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import uuid

import httpx
import numpy as np
from PIL import Image, ImageOps

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO / 'runs/live-trial-v1'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2), encoding='utf-8')
    temporary.replace(path)


def frames():
    manifest = REPO / 'data/curation/crab-training-frozen-v2/frozen.jsonl'
    rows = [json.loads(line) for line in manifest.read_text(encoding='utf-8').splitlines()]
    chosen, counts = [], Counter()
    for row in sorted(rows, key=lambda row: row['asset_id']):
        if row['split'] != 'validation':
            continue
        species = row['objects'][0]['species_id']
        if counts[species] >= 2:
            continue
        path = Path(row['source_root']) / row['source']
        assert sha(path) == row['sha256'], 'Development source changed'
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image).convert('RGB')
            scale = min(960/max(image.size), max(1, 224/min(image.size)))
            image = image.resize(tuple(round(edge*scale) for edge in image.size))
            encoded = io.BytesIO()
            image.save(encoded, 'JPEG', quality=86)
        assert len(encoded.getvalue()) <= 1024*1024
        chosen.append((row['asset_id'], species, encoded.getvalue()))
        counts[species] += 1
    assert len(chosen) == 4, 'Expected two development photos from each supported species'
    return chosen


def trial(serve, count):
    os.chdir(REPO)
    ROOT.mkdir(parents=True, exist_ok=True)
    # Refuse existing listeners instead of stopping another app.
    for port in (8181, 5174):
        with socket.socket() as check:
            check.bind(('127.0.0.1', port))
    if (ROOT/'report.json').exists():
        raise RuntimeError('This trial already has results; preserve them and use a new run version')
    stop = ROOT/'stop.request'
    if stop.exists():
        stop.unlink()
    plan = json.loads((REPO/'runs/reviewed-retrain-v1/plan.json').read_text())
    protected = {path: sha(path) for path in plan['protected_sha256']}
    assert protected == plan['protected_sha256'], 'Protected inputs changed'
    pair = {task: REPO/f'runs/reviewed-retrain-v1/artifacts/{task}/weights/best.pt'
            for task in ('classifier', 'detector')}
    expected = json.loads((REPO/'docs/qa/live-pipeline-v1/candidate-compatibility.json').read_text())
    assert all(sha(path) == expected[f'{task}_sha256'] for task, path in pair.items())
    node = shutil.which('node') or 'C:/Program Files/nodejs/node.exe'
    env = {**os.environ, 'APP_ENV': 'development', 'DATA_DIR': str(ROOT/'data'),
           'DATABASE_URL': f'sqlite:///{ROOT / "trial.db"}', 'MODEL_MANIFEST': '',
           'EXPERIMENTAL_CLASSIFIER': str(pair['classifier']), 'EXPERIMENTAL_CRAB_DETECTOR': str(pair['detector']),
           'EXPERIMENTAL_CRAB_VERIFIER': '', 'USE_BUNDLED_CLASSIFIER': 'false', 'CLAMAV_HOST': '',
           'LIVE_PIPELINE_V2': 'true', 'VITE_LIVE_PIPELINE_V2': 'true',
           'LIVE_CLASSIFIER_DEVICE': '0', 'LIVE_DETECTOR_DEVICE': '0',
           'ALLOWED_ORIGINS': 'http://127.0.0.1:5174', 'SHELLFIE_TRIAL_API_PORT': '8181',
           'SHELLFIE_API_TARGET': 'http://127.0.0.1:8181', 'YOLO_AUTOINSTALL': 'false',
           'YOLO_OFFLINE': 'true', 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1',
           'YOLO_CONFIG_DIR': str(ROOT/'ultralytics')}
    state = dict(status='starting', supervisor_pid=os.getpid(), url='http://127.0.0.1:5174',
                 api_url='http://127.0.0.1:8181', offline_socket_guard=True)
    children = []
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    try:
        with (ROOT/'backend.log').open('w') as backend_log, (ROOT/'frontend.log').open('w') as frontend_log:
            children.append(subprocess.Popen([sys.executable, 'scripts/live_trial_server.py'], env=env,
                stdout=backend_log, stderr=subprocess.STDOUT, creationflags=flags))
            children.append(subprocess.Popen([node, 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1',
                '--port', '5174', '--strictPort'], env=env, stdout=frontend_log, stderr=subprocess.STDOUT, creationflags=flags))
            state['child_pids'] = [child.pid for child in children]
            save(ROOT/'state.json', state)
            with httpx.Client(base_url=state['url'], timeout=60, trust_env=False) as client:
                for _ in range(60):
                    if any(child.poll() is not None for child in children):
                        raise RuntimeError('Trial server exited; see run logs')
                    try:
                        if client.get('/api/ready').status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(.5)
                else:
                    raise RuntimeError('Trial readiness timed out')
                assert 'Shellfie' in client.get('/').text
                transformed = client.get('/frontend/liveIdentification.ts').text
                assert '"VITE_LIVE_PIPELINE_V2": "true"' in transformed or '"VITE_LIVE_PIPELINE_V2":"true"' in transformed
                model = client.get('/api/model').json()
                assert model['available'] and expected['metadata']['version'] == model['version']
                client.headers['X-CSRF-Token'] = client.get('/api/session').json()['csrf_token']
                samples = frames()
                outputs, elapsed = [], []
                for i in range(count+5):
                    # Repeat whole development photos in blocks; these are not motion clips or independent samples.
                    sample = samples[(max(0, i-5)//max(1, count//len(samples))) % len(samples)]
                    stream = str(uuid.uuid5(uuid.NAMESPACE_URL, f'local-trial-{sample[0]}'))
                    started = time.perf_counter()
                    response = client.post('/api/live-identification-v2',
                        files={'file': ('frame.jpg', sample[2], 'image/jpeg')},
                        data=dict(stream_id=stream, sequence=i, capture_ms=time.monotonic()*1000, schema_version='shellfie.live.v2'))
                    duration = (time.perf_counter()-started)*1000
                    assert response.status_code == 200, response.text
                    result = response.json()
                    assert result['runtime']['classifier_device'] == result['runtime']['detector_device'] == '0'
                    if i >= 5:
                        outputs.append(dict(asset_id=sample[0], expected_species=sample[1], **result))
                        elapsed.append(duration)
                    if i in (4, 29, 54, 79, count+4):
                        print(f'Processed {i+1}/{count+5} replay requests', flush=True)
                def stats(values):
                    return dict(median_ms=float(np.median(values)), p95_ms=float(np.percentile(values, 95)))
                report = dict(status='passed', scope='offline local HTTP photo replay; not real-camera/motion acceptance',
                    warmup_requests=5, timed_requests=count, unique_development_photos=len(samples),
                    photo_repetitions_are_not_independent=True, calibration_test_used=False,
                    model=model, devices=dict(classifier='cuda:0', detector='cuda:0'),
                    request_roundtrip=stats(elapsed), sequential_replay_fps=1000/float(np.mean(elapsed)),
                    stages={stage: stats([r['timings_ms'][stage] for r in outputs]) for stage in outputs[0]['timings_ms']},
                    classification_batches=sum(r['counts']['classifier_batch'] for r in outputs),
                    skipped_classifications=sum(r['counts']['classification_skipped'] for r in outputs),
                    visible_subjects=sum(len(r['subjects']) for r in outputs),
                    reasons=dict(Counter(str(r['reason']) for r in outputs)),
                    decisions=dict(Counter(s['decision'] for r in outputs for s in r['subjects'])),
                    offline_socket_guard=True, frontend_v2_verified=True, approved_for_release=False)
                assert all(sha(path) == value for path, value in protected.items())
                report['protected_inputs_preserved'] = True
                save(ROOT/'responses.json', outputs)
                save(ROOT/'report.json', report)
                print(json.dumps(report, indent=2), flush=True)
            state.update(status='serving' if serve else 'completed', report=str(ROOT/'report.json'))
            save(ROOT/'state.json', state)
            while serve and not stop.exists():
                if any(child.poll() is not None for child in children):
                    raise RuntimeError('A trial server stopped')
                time.sleep(1)
    except BaseException as error:
        state.update(status='failed', error=f'{type(error).__name__}: {error}')
        save(ROOT/'state.json', state)
        raise
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if state['status'] != 'failed':
            state['status'] = 'stopped'
            save(ROOT/'state.json', state)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serve', action='store_true')
    parser.add_argument('--stop', action='store_true')
    parser.add_argument('--frames', type=int, default=100)
    args = parser.parse_args()
    if args.stop:
        (ROOT/'stop.request').write_text('User requested trial shutdown', encoding='utf-8')
    else:
        if args.frames < 100:
            parser.error('Use at least100 timed requests')
        trial(args.serve, args.frames)

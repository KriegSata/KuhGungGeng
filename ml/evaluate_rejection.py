"""Cache checksum-bound historical QA media; evaluate locally without promoting labels or weights."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path
import uuid

import httpx
from PIL import Image, ImageOps

from .bulk_review import digest, write_json
from .prepare_reviewed_training import lines, load, save_lines

MANIFESTS = [Path('docs/qa/manifests')/name for name in ['qa100.jsonl', 'heldout.jsonl', 'fish-heldout.jsonl']]


def outcome(expected, outputs):
    named=sorted({subject['species_id'] for output in outputs for subject in output['subjects'] if subject['species_id']})
    return dict(named_species=named,
        false_public_box=expected=='non-crab' and any(output['subjects'] for output in outputs),
        false_species_acceptance=expected in {'non-crab','unknown'} and bool(named))


def prepare(root):
    root.mkdir(parents=True, exist_ok=True)
    (root/'images').mkdir(exist_ok=True)
    unique = {}
    for manifest in MANIFESTS:
        for row in lines(manifest):
            if row['sha256'] in unique:
                if unique[row['sha256']]['expected'] != row['expected']:
                    raise ValueError('Conflicting historical ground truth')
                continue
            unique[row['sha256']] = dict(row, historical_manifest=str(manifest),
                local_photo=f"images/{row['sha256']}.jpg", review_status='historical_source_label_not_new_human_approval')
    def fetch(row):
        path = root/row['local_photo']
        if path.exists():
            if digest(path) != row['sha256']:
                raise ValueError('Cached historical photo changed')
            return row
        if not row['photo'].startswith('https://inaturalist-open-data.s3.amazonaws.com/'):
            raise ValueError('Unexpected historical source host')
        with httpx.Client(timeout=30, follow_redirects=False, trust_env=False) as client:
            response = client.get(row['photo'])
            response.raise_for_status()
        content = response.content
        import hashlib
        if hashlib.sha256(content).hexdigest() != row['sha256']:
            raise ValueError('Historical source checksum mismatch')
        with Image.open(BytesIO(content)) as image:
            image.load()
        path.write_bytes(content)
        return row
    ready, errors = [], []
    def attempt(row):
        try:
            return fetch(row), None
        except Exception as error:
            return None, dict(sha256=row['sha256'], photo=row['photo'], error=f'{type(error).__name__}: {error}')
    with ThreadPoolExecutor(max_workers=6) as pool:
        for row, error in pool.map(attempt, unique.values()):
            if row:
                ready.append(row)
            else:
                errors.append(error)
    save_lines(root/'cases.jsonl', ready)
    write_json(root/'acquisition.json', dict(cached=len(ready), unavailable=len(errors), errors=errors,
        source_manifests_sha256={str(p):digest(p) for p in MANIFESTS}, training_use=False,
        license_and_attribution_preserved=True, split_membership_changed=False))
    print(f'Historical QA cache: {len(ready)} ready; {len(errors)} unavailable', flush=True)


def evaluate(root):
    # Install network guard before importing model code; cache acquisition is a separate command.
    import sys
    from scripts.live_trial_server import allow_loopback
    sys.addaudithook(allow_loopback)
    os.environ['YOLO_AUTOINSTALL']='false'
    os.environ['YOLO_OFFLINE']='true'
    os.environ.setdefault('YOLO_CONFIG_DIR', str((root/'ultralytics').resolve()))
    from ultralytics import settings
    settings.update({'sync': False})
    from backend.classifier import ExperimentalClassifier
    from backend.classifier_catalog import CLASSES
    from backend.live_pipeline import LiveModelAdapter, LivePipeline
    checkpoint=Path('runs/reviewed-retrain-v1/artifacts/classifier/weights/best.pt')
    detector=Path('runs/reviewed-retrain-v1/artifacts/detector/weights/best.pt')
    if (root/'results.json').exists():
        raise ValueError('Results already exist; preserve this evaluation version')
    classifier=ExperimentalClassifier(str(checkpoint), set(CLASSES), detector_checkpoint=str(detector))
    adapter=LiveModelAdapter(classifier, '0', '0')
    pipeline=LivePipeline()
    cases=list(lines(root/'cases.jsonl'))
    frozen=list(lines(Path('data/curation/crab-training-frozen-v2/frozen.jsonl')))
    training_hashes={r['sha256'] for r in frozen if r['split']=='train'}
    sealed_hashes={r['sha256'] for r in frozen if r['split'] in {'calibration','test'}}
    if any(row['sha256'] in sealed_hashes for row in cases):
        raise ValueError('Historical regression overlaps reserved calibration/test source bytes')
    results=[]
    for index, row in enumerate(cases):
        path=root/row['local_photo']
        if digest(path)!=row['sha256']:
            raise ValueError('Cached source changed')
        with Image.open(path) as source:
            image=ImageOps.exif_transpose(source).convert('RGB')
            scale=min(960/max(image.size), max(1, 224/min(image.size)))
            image=image.resize(tuple(round(edge*scale) for edge in image.size))
            # Match browser JPEG input and backend sanitization before inference.
            stream=BytesIO();image.save(stream,'JPEG',quality=86);stream.seek(0)
            image=Image.open(stream).convert('RGB')
        camera=str(uuid.uuid4())
        outputs=[pipeline.process('rejection-diagnostic',camera,seq,float(seq),image,adapter,
                                 {name:name for name in classifier.labels}) for seq in range(4)]
        result=dict(row, evaluation_id=f'REG-{index+1:03d}',
            exact_overlap_current_training=row['sha256'] in training_hashes,
            raw_proposal_max=max(output['counts']['detections'] for output in outputs),
            tracked_max=max(output['counts']['tracked'] for output in outputs),
            verified_max=max(output['counts']['verified'] for output in outputs),
            public_box_max=max(len(output['subjects']) for output in outputs),
            **outcome(row['expected'], outputs),
            final_reason=outputs[-1]['reason'])
        results.append(result)
        if (index+1)%20==0:
            print(f'Evaluated {index+1}/{len(cases)} historical photos',flush=True)
    save_lines(root/'predictions.jsonl',results)
    def rates(group):
        return dict(photos=len(group), false_public_boxes=sum(r['false_public_box'] for r in group),
            false_species_acceptances=sum(r['false_species_acceptance'] for r in group),
            any_public_box=sum(r['public_box_max']>0 for r in group),
            raw_proposals=sum(r['raw_proposal_max']>0 for r in group))
    report=dict(scope='historical_source_labeled_regression_not_independent_acceptance',
        classifier_sha256=digest(checkpoint),detector_sha256=digest(detector),
        manifest_sha256=digest(root/'cases.jsonl'), images=len(results), repeat_updates_per_image=4,
        non_crab=rates([r for r in results if r['expected']=='non-crab']),
        unknown_crab=rates([r for r in results if r['expected']=='unknown']),
        by_label={label:rates([r for r in results if r['label']==label]) for label in sorted({r['label'] for r in results})},
        supported_species_regression={species:dict(photos=len(group), named=sum(bool(r['named_species']) for r in group),
            only_correct_name=sum(r['named_species']==[species] for r in group))
            for species in classifier.labels if (group:=[r for r in results if r['expected']==species])},
        people_hand_cases=0, independent_eight_species_evaluation=False,
        offline_inference_guard=True, calibrated_policy_applied=False, policy_version=pipeline.policy.version,
        activated=False, sealed_test_evaluated=False, approved_for_release=False,
        limitations=['Historical QA source labels need current human verification; prior tuning/exposure makes this regression only.',
            'No people/hand photos; coverage is absent, not a passing rejection result.',
            'Four repeated still frames exercise temporal naming, not motion or independent observations.',
            'Frozen validation/calibration/test pixels are not used by this historical diagnostic.',
            'Unknown crabs may be boxed; accepting a known species name is the rejection failure.',
            'No threshold/model changes based on these historical regression results.'])
    write_json(root/'results.json',report)
    print(json.dumps({k:report[k] for k in ['images','non_crab','unknown_crab','people_hand_cases']},indent=2),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['prepare','evaluate'])
    p.add_argument('output',type=Path)
    a=p.parse_args()
    (prepare if a.command=='prepare' else evaluate)(a.output)

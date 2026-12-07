"""Isolated experimental GPU retraining on frozen reviewed train/validation data.

Partial validation permits an experiment, not eight-species selection/release.
No calibration/test data or active checkpoint is changed.
"""
import argparse
from datetime import datetime, timezone
import gc
import json
import os
from pathlib import Path
import shutil
import time
import traceback
from urllib.request import urlopen

from .bulk_review import digest, write_json
from .prepare_reviewed_training import load, lines


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    temporary.replace(path)


def update_handoff(plan, status):
    path=Path('docs/crab-ai-implementation-handoff.md')
    if not path.exists():
        return
    states=', '.join(f"{task}: {value['status']} ({value.get('epochs_completed',0)}/{value['epochs_requested']} epochs)"
                     for task,value in status['tasks'].items())
    line=(f"- Retraining worker: **{status['status']}**; {states}. "
          "Current run `runs/reviewed-retrain-v1/`; read its `status.json` before resuming or starting another job. "
          f"CUDA mixed precision; classifier batch128,detector automatic batch target85% VRAM,detector workers{status['tasks']['detect'].get('workers',4)}. "
          "Eight training species;only two validation species. No eight-species accuracy/release claim, "
          "calibration/test use or active-model replacement. [Run guide](qa/retraining-v1/README.md).")
    text=path.read_text(encoding='utf-8')
    if any(l.startswith('- Retraining worker:') for l in text.splitlines()):
        text='\n'.join(line if l.startswith('- Retraining worker:') else l for l in text.splitlines())+'\n'
    else:
        text=text.replace('## Resume here\n\n','## Resume here\n\n'+line+'\n',1)
    path.write_text(text,encoding='utf-8')


def link_checked(origin, destination, expected):
    if digest(origin)!=expected:
        raise ValueError(f'Export checksum changed: {origin}')
    destination.parent.mkdir(parents=True,exist_ok=True)
    try:
        os.link(origin,destination)
    except OSError:
        shutil.copyfile(origin,destination)


def prepare(frozen, exported, checkpoint, output):
    if output.exists():
        raise ValueError('Run exists; choose a new run version')
    readiness=load(frozen/'readiness.json');report=load(exported/'export-summary.json')
    if digest(frozen/'frozen.jsonl')!=readiness['frozen_manifest_sha256'] or report['frozen_manifest_sha256']!=readiness['frozen_manifest_sha256']:
        raise ValueError('Frozen/export versions disagree')
    records=lines(frozen/'frozen.jsonl')
    allowed={r['asset_id']:r for r in records if r['split'] in {'train','validation'}}
    classes=load(frozen/'class-map.json')['ordered_species_ids']
    crop_rows=lines(exported/'crop-manifest.jsonl');det_rows=lines(exported/'detection-manifest.jsonl')
    if not checkpoint.is_file() or len(classes)!=8:
        raise ValueError('Current eight-class checkpoint and class map required')
    output.mkdir(parents=True)
    data=output/'data'
    # Empty val directories preserve all eight class indices even when only two
    # species have validation pixels. They create no synthetic validation data.
    for split in ['train','val']:
        for species in classes:
            (data/'classification'/split/species).mkdir(parents=True,exist_ok=True)
    objects={obj['object_id']:(r,obj) for r in allowed.values() for obj in r['objects']}
    for row in crop_rows:
        original,obj=objects[row['object_id']]
        if row['split']!=original['split'] or row['species_id']!=obj['species_id']:
            raise ValueError('Crop partition or species disagrees with reviewed data')
        relative=Path(row['file'])
        source=(exported/relative).resolve(strict=True)
        if not source.is_relative_to(exported.resolve()):
            raise ValueError('Unsafe crop path')
        link_checked(source,data/relative,row['sha256'])
    for row in det_rows:
        if row['asset_id'] not in allowed or row['split']!=allowed[row['asset_id']]['split']:
            raise ValueError('Detector export contains a non-training partition')
        for key,sha in [('image','image_sha256'),('label','label_sha256')]:
            relative=Path(row[key]);source=(exported/relative).resolve(strict=True)
            if not source.is_relative_to(exported.resolve()):
                raise ValueError('Unsafe detector path')
            link_checked(source,data/relative,row[sha])
    detection_yaml=data/'detection/data.yaml'
    detection_yaml.write_text(f'path: {json.dumps((data/"detection").resolve().as_posix())}\ntrain: images/train\nval: images/val\nnames:\n  0: crab\n',encoding='utf-8')
    initial=output/'initial';initial.mkdir()
    species_initial=initial/'species.pt'
    shutil.copyfile(checkpoint,species_initial)
    # Official Ultralytics initialization only; not a crab-trained detector.
    url='https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt'
    detector_initial=initial/'yolov8n.pt'
    with urlopen(url,timeout=60) as response, detector_initial.open('wb') as target:
        total=0
        while chunk:=response.read(1024*1024):
            total+=len(chunk)
            if total>30*1024*1024:
                raise ValueError('Unexpected detector initializer size')
            target.write(chunk)
    if detector_initial.stat().st_size<1024*1024:
        raise ValueError('Incomplete detector initializer')
    protected={str(checkpoint.resolve()):digest(checkpoint),str(frozen/'frozen.jsonl'):digest(frozen/'frozen.jsonl'),
               str(Path('data/curation/new-photos-frozen-v1/frozen.jsonl')):digest(Path('data/curation/new-photos-frozen-v1/frozen.jsonl')),
               str(Path('requirements-training.lock')):digest(Path('requirements-training.lock'))}
    common=dict(device='0',workers=4,amp=True,seed=42,deterministic=True,cache=False,plots=False,
                save=True,save_period=10,patience=10,exist_ok=False,project=str((output/'artifacts').resolve()))
    plan=dict(schema_version='shellfie.experimental-retraining.v1',created_at=timestamp(),run_root=str(output.resolve()),
              dataset_manifest_sha256=readiness['frozen_manifest_sha256'],ordered_species_ids=classes,
              missing_validation_species=readiness['missing_species_by_split']['validation'],
              protected_sha256=protected,calibration_test_used=False,approved_for_release=False,
              training_inputs_sha256={str(exported/'crop-manifest.jsonl'):digest(exported/'crop-manifest.jsonl'),
                                      str(exported/'detection-manifest.jsonl'):digest(exported/'detection-manifest.jsonl'),
                                      str(detection_yaml):digest(detection_yaml)},
              initializers=dict(classifier=dict(path=str(species_initial.resolve()),sha256=digest(species_initial),source=str(checkpoint)),
                                detector=dict(path=str(detector_initial.resolve()),sha256=digest(detector_initial),source=url)),
              tasks=[dict(task='classify',model=str(species_initial.resolve()),arguments=dict(common,name='classifier',
                         data=str((data/'classification').resolve()),epochs=30,imgsz=224,batch=128,optimizer='AdamW',
                         lr0=.001,weight_decay=.0005,scale=.1,erasing=0.,auto_augment=None,dropout=.1,cos_lr=True)),
                     dict(task='detect',model=str(detector_initial.resolve()),arguments=dict(common,name='detector',
                         data=str(detection_yaml.resolve()),epochs=40,imgsz=640,batch=.85,optimizer='SGD',
                         lr0=.01,weight_decay=.0005,cos_lr=True,close_mosaic=10))],
              limitations=['Experimental candidates only; validation covers two species',
                           'No full eight-species accuracy or release claim; best checkpoints selected on partial validation',
                           'No admitted hard negatives/unknown crab species/tracking clips',
                           'Cleanlab grouped out-of-fold audit has not been performed',
                           'No calibration/test inference or active model replacement'])
    write_json(output/'plan.json',plan)
    atomic_json(output/'status.json',dict(status='prepared',updated_at=timestamp(),training_started=False,
                tasks={t['task']:dict(status='pending',epochs_requested=t['arguments']['epochs']) for t in plan['tasks']},
                approved_for_release=False,calibration_test_used=False))
    return plan


def run(plan_path):
    plan=load(plan_path);root=Path(plan['run_root']);status=load(root/'status.json')
    if status['status']!='prepared':
        raise ValueError('This run already started; inspect its status/checkpoints before any resume')
    with (root/'worker.lock').open('x',encoding='utf-8') as stream:
        stream.write(str(os.getpid()))
    for key,folder in [('YOLO_CONFIG_DIR','ultralytics'),('MPLCONFIGDIR','matplotlib')]:
        os.environ.setdefault(key,str(Path('.cache',folder).resolve()))
    os.environ['YOLO_AUTOINSTALL']='false'
    os.environ['YOLO_OFFLINE']='true'
    import torch
    from ultralytics import YOLO
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA is required for this run')
    status.update(status='running',pid=os.getpid(),updated_at=timestamp(),gpu=torch.cuda.get_device_name(0))
    atomic_json(root/'status.json',status)
    try:
        for task in plan['tasks']:
            name=task['task'];part=status['tasks'][name]
            for path,sha in {**plan['protected_sha256'],**plan['training_inputs_sha256']}.items():
                if digest(Path(path))!=sha:
                    raise ValueError(f'Protected input changed: {path}')
            if digest(Path(task['model']))!=plan['initializers']['classifier' if name=='classify' else 'detector']['sha256']:
                raise ValueError('Initializer changed')
            if (Path(task['arguments']['project'])/task['arguments']['name']).exists():
                raise ValueError('Candidate destination already exists')
            status['current_task']=name
            part.update(status='starting',started_at=timestamp(),epochs_completed=0)
            atomic_json(root/'status.json',status)
            model=YOLO(task['model'],task=name)
            started=time.monotonic()
            def train_start(trainer):
                if trainer.device.type!='cuda':
                    raise RuntimeError('Trainer did not select CUDA')
                if name=='classify':
                    actual=[trainer.data['names'][i] for i in range(len(trainer.data['names']))]
                    if actual!=plan['ordered_species_ids']:
                        raise ValueError('Training class order changed')
                    # Verify actual loader targets, not just folder presence.
                    for loader in (trainer.train_loader,trainer.test_loader):
                        for sample in loader.dataset.samples:
                            if actual[sample[1]]!=Path(sample[0]).parent.name:
                                raise ValueError('Classification loader remapped a validation species incorrectly')
                elif trainer.data['names']!={0:'crab'}:
                    raise ValueError('Detector must have a single crab class')
                part.update(status='training',device=str(trainer.device),amp=bool(trainer.amp),
                            batch=trainer.batch_size,save_dir=str(trainer.save_dir))
                status.update(training_started=True,updated_at=timestamp())
                atomic_json(root/'status.json',status)
                update_handoff(plan,status)
            def epoch_end(trainer):
                metrics={k:float(v) for k,v in trainer.metrics.items() if isinstance(v,(float,int))}
                part.update(epochs_completed=min(trainer.epoch+1, trainer.epochs),elapsed_seconds=time.monotonic()-started,partial_validation_metrics=metrics,
                            last_checkpoint=str(trainer.last),best_partial_validation_checkpoint=str(trainer.best),
                            peak_gpu_allocated_bytes=torch.cuda.max_memory_allocated(0))
                status['updated_at']=timestamp()
                atomic_json(root/'status.json',status)
            model.add_callback('on_train_start',train_start)
            model.add_callback('on_fit_epoch_end',epoch_end)
            model.train(**task['arguments'])
            part.update(status='completed',finished_at=timestamp(),elapsed_seconds=time.monotonic()-started)
            atomic_json(root/'status.json',status)
            update_handoff(plan,status)
            write_json(Path(part['save_dir'])/'candidate-report.json',dict(task=name,partial_validation_only=True,
                       dataset_manifest_sha256=plan['dataset_manifest_sha256'],approved_for_release=False,
                       calibration_test_used=False,ordered_species_ids=plan['ordered_species_ids'] if name=='classify' else ['crab'],
                       missing_validation_species=plan['missing_validation_species'],limitations=plan['limitations']))
            if name=='classify':
                from .evaluate_reviewed_validation import capture
                evaluation=root/'evaluation/classifier-validation'
                result=capture(Path('data/curation/crab-training-frozen-v2'),Path(part['best_partial_validation_checkpoint']),
                               evaluation,device='0',batch=64)
                part['native_crop_validation']=dict(report=str(evaluation/'summary.json'),metrics=result)
                atomic_json(root/'status.json',status)
            del model
            gc.collect()
            torch.cuda.empty_cache()
        for path,sha in plan['protected_sha256'].items():
            if digest(Path(path))!=sha:
                raise RuntimeError('Protected input changed during training')
        status.update(status='completed',updated_at=timestamp(),current_task=None,protected_inputs_preserved=True)
        atomic_json(root/'status.json',status)
        update_handoff(plan,status)
    except BaseException as error:
        status.update(status='failed',updated_at=timestamp(),error=f'{type(error).__name__}: {error}',traceback=traceback.format_exc())
        atomic_json(root/'status.json',status)
        update_handoff(plan,status)
        raise


def resume_detector(plan_path):
    """Resume an inspected loader failure with saved optimizer/EMA, workers=0."""
    plan=load(plan_path);root=Path(plan['run_root']);status=load(root/'status.json')
    if status['status']!='failed' or status['tasks']['classify']['status']!='completed':
        raise ValueError('Only an inspected failed detector run can use this recovery')
    if 'DataLoader worker' not in status.get('error',''):
        raise ValueError('Recovery is limited to the recorded Windows loader failure')
    for path,sha in plan['protected_sha256'].items():
        if digest(Path(path))!=sha:
            raise ValueError('Protected input changed')
    recovery=root/'detector-workers0-recovery';recovery.mkdir()
    write_json(recovery/'failure-status.json',status)
    part=status['tasks']['detect'];checkpoint=recovery/'resume.pt'
    shutil.copyfile(part['last_checkpoint'],checkpoint)
    status.update(status='running',pid=os.getpid(),updated_at=timestamp(),current_task='detect',
                  loader_recovery=dict(workers_before=4,workers_after=0,checkpoint=str(checkpoint),checkpoint_sha256=digest(checkpoint),
                                       completed_epochs_before=part['epochs_completed']))
    status.pop('error',None);status.pop('traceback',None)
    part.update(status='resuming',workers=0)
    atomic_json(root/'status.json',status);update_handoff(plan,status)
    os.environ.setdefault('YOLO_CONFIG_DIR',str(Path('.cache/ultralytics').resolve()))
    os.environ['YOLO_AUTOINSTALL']='false';os.environ['YOLO_OFFLINE']='true'
    import torch
    from ultralytics import YOLO
    model=YOLO(str(checkpoint),task='detect')
    elapsed=part['elapsed_seconds'];started=time.monotonic()
    def epoch_end(trainer):
        part.update(status='training',epochs_completed=min(trainer.epoch+1, trainer.epochs),elapsed_seconds=elapsed+time.monotonic()-started,
                    partial_validation_metrics={k:float(v) for k,v in trainer.metrics.items() if isinstance(v,(int,float))},
                    last_checkpoint=str(trainer.last),best_partial_validation_checkpoint=str(trainer.best))
        status['updated_at']=timestamp();atomic_json(root/'status.json',status)
    model.add_callback('on_fit_epoch_end',epoch_end)
    try:
        model.train(resume=True,workers=0,batch=part['batch'],device='0',save_dir=part['save_dir'])
        part.update(status='completed',finished_at=timestamp())
        for path,sha in plan['protected_sha256'].items():
            if digest(Path(path))!=sha:
                raise RuntimeError('Protected input changed during resumed training')
        write_json(Path(part['save_dir'])/'candidate-report.json',dict(task='detect',partial_validation_only=True,
                   dataset_manifest_sha256=plan['dataset_manifest_sha256'],approved_for_release=False,calibration_test_used=False,
                   ordered_species_ids=['crab'],missing_validation_species=plan['missing_validation_species'],
                   loader_recovery=status['loader_recovery'],limitations=plan['limitations']))
        status.update(status='completed',current_task=None,updated_at=timestamp(),protected_inputs_preserved=True)
        atomic_json(root/'status.json',status);update_handoff(plan,status)
    except BaseException as error:
        status.update(status='failed',updated_at=timestamp(),error=f'{type(error).__name__}: {error}',traceback=traceback.format_exc())
        atomic_json(root/'status.json',status);update_handoff(plan,status)
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('prepare')
    for name in ['frozen','exported','checkpoint','output']:
        p.add_argument(name,type=Path)
    p=sub.add_parser('run');p.add_argument('plan',type=Path)
    p=sub.add_parser('resume-detector');p.add_argument('plan',type=Path)
    args=parser.parse_args()
    if args.command=='prepare':
        p=prepare(args.frozen,args.exported,args.checkpoint,args.output)
        print(f"Prepared isolated candidate run: {p['run_root']}")
    elif args.command=='run':
        run(args.plan)
    else:
        resume_detector(args.plan)

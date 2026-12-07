"""Capture a classifier-only development baseline; never open sealed pixels."""
import argparse
from collections import Counter
import math
import os
from pathlib import Path
import time

from PIL import Image, ImageOps

from .bulk_review import digest, write_json
from .prepare_reviewed_training import load, lines, save_lines


def summarize(predictions, labels, confidence=.70, margin=.15):
    matrix = {label: {pred: 0 for pred in labels} for label in labels}
    accepted = correct = accepted_correct = 0
    per_species = {}
    for row in predictions:
        scores = row['probabilities']
        if len(scores) != len(labels) or not all(math.isfinite(p) and 0 <= p <= 1 for p in scores) or abs(sum(scores)-1)>1e-4:
            raise ValueError('Invalid full probability vector')
        order = sorted(range(len(scores)),key=scores.__getitem__,reverse=True)
        pred = labels[order[0]]
        truth = row['true_species_id']
        named = scores[order[0]] >= confidence and scores[order[0]]-scores[order[1]] >= margin
        matrix[truth][pred] += 1
        accepted += named
        correct += truth == pred
        accepted_correct += named and truth == pred
        row.update(top1_species_id=pred, correct=truth==pred, accepted_by_score_rule=named,
                   confidence=scores[order[0]], margin=scores[order[0]]-scores[order[1]])
    for truth in labels:
        support = sum(matrix[truth].values())
        predicted = sum(matrix[t][truth] for t in labels)
        tp = matrix[truth][truth]
        precision = tp/predicted if predicted else None
        recall = tp/support if support else None
        f1 = 2*tp/(support+predicted) if support else None
        per_species[truth] = dict(support=support, precision=precision, recall=recall, f1=f1)
    n = len(predictions)
    return dict(crops=n, top1_correct=correct, top1_accuracy=correct/n if n else None,
                accepted=accepted, abstained=n-accepted, wrong_named=accepted-accepted_correct,
                coverage=accepted/n if n else None, accepted_correct=accepted_correct,
                selective_accuracy=accepted_correct/accepted if accepted else None,
                per_species=per_species, confusion_matrix=matrix,
                supported_species_macro_f1=sum(p['f1'] for p in per_species.values() if p['support'])/
                                          max(1,sum(bool(p['support']) for p in per_species.values())),
                unsupported_species=[label for label in labels if not per_species[label]['support']],
                macro_f1_all_eight_species=None if any(not p['support'] for p in per_species.values()) else
                    sum(p['f1'] for p in per_species.values())/len(labels))


def capture(frozen_directory, checkpoint, output, device='0', batch=16, *, split='validation'):
    if split not in {'validation', 'calibration'}:
        raise ValueError('Only development validation or calibration may be opened')
    if output.exists():
        raise ValueError('Output exists; choose a new baseline version')
    if batch < 1:
        raise ValueError('Batch must be positive')
    manifest = frozen_directory/'frozen.jsonl'
    ready = load(frozen_directory/'readiness.json')
    if digest(manifest) != ready['frozen_manifest_sha256']:
        raise ValueError('Frozen manifest checksum changed')
    records = [r for r in lines(manifest) if r['split']==split]
    if not records or any(r.get('train_only_reasons') for r in records):
        raise ValueError('Need reviewed source-group validation without known exposure flags')
    if not checkpoint.is_file():
        raise FileNotFoundError('Local classifier checkpoint required; never download weights')
    model_hash = digest(checkpoint)
    os.environ.setdefault('YOLO_CONFIG_DIR',str(Path('.cache/ultralytics').resolve()))
    os.environ['YOLO_AUTOINSTALL']='false'
    os.environ['YOLO_OFFLINE']='true'
    import torch
    import ultralytics
    from ultralytics import YOLO
    model = YOLO(str(checkpoint), task='classify')
    labels = [model.names[i] for i in range(len(model.names))]
    if model.task != 'classify' or len(labels)!=len(set(labels)):
        raise ValueError('Invalid classifier class mapping')
    pending, predictions, timings = [], [], []
    warmed = False
    def infer():
        nonlocal warmed
        if not pending:
            return
        if not warmed:
            for _ in range(5):
                model.predict(source=pending[0][2],imgsz=224,device=device,half=False,verbose=False)
            warmed=True
        if device != 'cpu':
            torch.cuda.synchronize()
        start=time.perf_counter()
        results=model.predict(source=[c for _,_,c in pending],imgsz=224,device=device,half=False,verbose=False)
        if device != 'cpu':
            torch.cuda.synchronize()
        timings.append(dict(batch_size=len(pending),classifier_batch_ms=(time.perf_counter()-start)*1000))
        for (row,obj,_), result in zip(pending,results,strict=True):
            predictions.append(dict(asset_id=row['asset_id'],object_id=obj['object_id'],split=split,
                                    frozen_leakage_group=row['frozen_leakage_group'],true_species_id=obj['species_id'],
                                    source_sha256=row['sha256'],probabilities=[float(p) for p in result.probs.data.cpu().tolist()]))
        pending.clear()
    for row in records:
        if row.get('verification_status') != 'reviewed' or row.get('training_rights') is not True:
            raise ValueError('Unreviewed baseline source')
        root=Path(row['source_root']).resolve(strict=True)
        path=(root/row['source']).resolve(strict=True)
        if not path.is_relative_to(root) or digest(path)!=row['sha256']:
            raise ValueError('Baseline source checksum/path changed')
        with Image.open(path) as source:
            image=ImageOps.exif_transpose(source).convert('RGB')
        for obj in row['objects']:
            if obj['box_review_status']!='reviewed' or obj['species_review_status'] not in {'user_reviewed','expert_reviewed'}:
                raise ValueError('Unreviewed baseline object')
            x1,y1,x2,y2=obj['bbox_xyxy']
            crop=image.crop((math.floor(x1*image.width),math.floor(y1*image.height),math.ceil(x2*image.width),math.ceil(y2*image.height)))
            pending.append((row,obj,crop))
            if len(pending)==batch:
                infer()
    infer()
    metrics=summarize(predictions,labels)
    if digest(checkpoint)!=model_hash:
        raise ValueError('Checkpoint changed during evaluation')
    output.mkdir(parents=True)
    save_lines(output/'predictions.jsonl',predictions)
    report=dict(task='classifier_only_partial_development_'+split,split=split,images=len(records),
                group_count=len({r['frozen_leakage_group'] for r in records}),ordered_species_ids=labels,
                model_path=str(checkpoint),model_sha256=model_hash,manifest_sha256=digest(manifest),
                predictions_sha256=digest(output/'predictions.jsonl'),metrics=metrics,
                inference=dict(device=device,precision='float32',imgsz=224,batch=batch,warmup_calls=5,
                               preprocessing='Reviewed native crop floor/ceil; EXIF RGB; native Ultralytics classifier transforms'),
                batch_timings=timings,thresholds=dict(confidence=.70,margin=.15,calibrated=False),
                environment=dict(torch=torch.__version__,ultralytics=ultralytics.__version__),
                training_started=False,sealed_test_evaluated=False,approved_for_release=False,
                limitations=['Only two supported species; no overall eight-species accuracy claim',
                             'Historical per-image model membership unavailable; known overlap conservatively restricted to training',
                             'Source/observer/perceptual grouping reduces leakage risk but cannot prove complete independence',
                             'Reviewed crops bypass detection, verification, quality gates and tracking',
                             'Batch timings exclude decoding/cropping/API; no live FPS comparison or latency gate assessed',
                             'Raw probabilities only; no hard-negative/unknown rejection, fitted calibration or final sealed evaluation'])
    write_json(output/'summary.json',report)
    return {k:metrics[k] for k in ['crops','top1_correct','accepted','wrong_named','unsupported_species']}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('frozen_directory',type=Path)
    p.add_argument('checkpoint',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--device',default='0')
    p.add_argument('--batch',type=int,default=16)
    a=p.parse_args()
    print(capture(a.frozen_directory,a.checkpoint,a.output,a.device,a.batch))

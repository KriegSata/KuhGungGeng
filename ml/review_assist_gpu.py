"""Cached GPU suggestions for the blue review layer, never human annotations."""
import argparse
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from ml.bulk_review import digest, write_json

POLICY='blue-segmentation-two-view-v1'


def iou(a,b):
    x=max(a[0],b[0]);y=max(a[1],b[1]);r=min(a[2],b[2]);t=min(a[3],b[3])
    overlap=max(0,r-x)*max(0,t-y)
    return overlap/max(1e-9,(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-overlap)


def merge_views(first,second):
    used=set();merged=[]
    for a in sorted(first,key=lambda x:-x['score']):
        choices=[(iou(a['xyxy'],b['xyxy']),j,b) for j,b in enumerate(second) if j not in used]
        overlap,j,b=max(choices,key=lambda x:x[0]) if choices else (0,None,None)
        if overlap>=.4:
            used.add(j)
            merged.append(dict(xyxy=((np.array(a['xyxy'])+b['xyxy'])/2).tolist(),score=(a['score']+b['score'])/2,support=2,assist_method='two_view_segmentation',view_iou=overlap))
        elif a['score']>=.50:
            merged.append(dict(a,support=1,assist_method='single_view_segmentation'))
    merged.extend(dict(b,support=1,assist_method='single_view_segmentation') for j,b in enumerate(second) if j not in used and b['score']>=.50)
    output=[]
    for box in sorted(merged,key=lambda b:(-b['support'],-b['score'])):
        if not any(iou(box['xyxy'],other['xyxy'])>.7 for other in output):output.append(box)
    return output


def fragment_union_candidates(boxes):
    """Offer a whole-subject alternative to overlapping part boxes; still unreviewed.

    Overlapping real individuals can also merge, so the caller must flag instance
    counts and visually inspect these candidates before issuing a review packet.
    """
    components=[]
    for index,box in enumerate(boxes):
        x,y,w,h=box['bbox'];linked=[]
        for j,other in enumerate(boxes[:index]):
            ox,oy,ow,oh=other['bbox'];overlap=max(0,min(x+w,ox+ow)-max(x,ox))*max(0,min(y+h,oy+oh)-max(y,oy))
            if overlap/max(1e-9,min(w*h,ow*oh))>=.28:linked.append(j)
        components.append({index})
        for j in linked:
            group=next(group for group in components if j in group)
            if group is not components[-1]:components[-1].update(group);components.remove(group)
    output=[]
    for group in components:
        members=[boxes[index] for index in sorted(group)]
        if len(members)==1:output.append(members[0]);continue
        left=min(b['bbox'][0] for b in members);top=min(b['bbox'][1] for b in members)
        right=max(b['bbox'][0]+b['bbox'][2] for b in members);bottom=max(b['bbox'][1]+b['bbox'][3] for b in members)
        output.append(dict(bbox=[left,top,right-left,bottom-top],box_source='assistant_assisted_draft',attributes=dict(box_review_status='pending',species_id='unknown',species_review_status='unreviewed',assist_method='overlapping_fragment_union',fragment_count=len(members),instance_count_review_required=True,human_approval_inherited=False)))
    return output


def result_boxes(result, width, height, flipped):
    boxes=[]
    polygons=result.masks.xy if result.masks is not None else []
    for index,(bounds,score) in enumerate(zip(result.boxes.xyxy.tolist(),result.boxes.conf.tolist())):
        x,y,r,b=bounds
        if index<len(polygons) and len(polygons[index]):
            poly=np.asarray(polygons[index]);lo=poly.min(axis=0);hi=poly.max(axis=0)
            # Do not replace a whole crab by a carapace-only mask.
            if (hi[0]-lo[0])*(hi[1]-lo[1]) >= .65*max(1,(r-x)*(b-y)):
                x,y=max(0,float(lo[0])-.015*width),max(0,float(lo[1])-.015*height)
                r,b=min(width,float(hi[0])+.015*width),min(height,float(hi[1])+.015*height)
        if flipped:x,r=width-r,width-x
        boxes.append(dict(xyxy=[x/width,y/height,r/width,b/height],score=float(score)))
    return boxes


def suggest(root,selection,output,batch_size=4):
    os.environ['YOLO_OFFLINE']='true';os.environ['YOLO_AUTOINSTALL']='false'
    import torch
    from ml.annotate_crabs import CONFIG,load_proposer
    root,selection,output=Path(root),Path(selection),Path(output);output.mkdir(parents=True,exist_ok=True)
    rows=json.loads(selection.read_text(encoding='utf-8'))['review_rows']
    metadata=dict(policy=POLICY,checkpoint_sha256=digest(CONFIG.parent/'models/yoloe-26m-seg.pt'),prompts_sha256=digest(CONFIG.parent/'crab-prompts.npz'),image_size=960,confidence=.20,device='cuda:0' if torch.cuda.is_available() else 'cpu',half=torch.cuda.is_available(),human_approval_inherited=False)
    if not torch.cuda.is_available():raise RuntimeError('This run requires the authorized RTX GPU training environment')
    metadata_path=output/'run.json'
    if metadata_path.exists() and json.loads(metadata_path.read_text())!=metadata:raise ValueError('Use a new output directory for changed suggestion policy')
    write_json(metadata_path,metadata)
    missing=[]
    for row in rows:
        path=output/f'{row["review_id"]}.json'
        if path.exists():
            prior=json.loads(path.read_text());assert prior['preview_sha256']==row['preview_sha256']
        else:missing.append(row)
    if not missing:return
    model=load_proposer(CONFIG)
    def predict(images):
        try:
            with torch.inference_mode():return model.predict(images,imgsz=960,device=0,half=True,batch=len(images),rect=False,conf=.20,iou=.45,agnostic_nms=True,verbose=False)
        except torch.cuda.OutOfMemoryError:
            if len(images)==1:raise
            torch.cuda.empty_cache();middle=len(images)//2
            return predict(images[:middle])+predict(images[middle:])
    for start in range(0,len(missing),batch_size):
        chunk=missing[start:start+batch_size];images=[]
        for row in chunk:
            assert digest(root/row['preview_file'])==row['preview_sha256']
            image=Image.open(root/row['preview_file']).convert('RGB');images.extend([image,ImageOps.mirror(image)])
        results=predict(images)
        for j,row in enumerate(chunk):
            image=images[j*2];first=result_boxes(results[j*2],*image.size,False);second=result_boxes(results[j*2+1],*image.size,True);proposals=merge_views(first,second)
            boxes=[]
            for proposal in proposals:
                x,y,r,b=proposal.pop('xyxy');attrs=dict(box_review_status='pending',species_review_status='unreviewed',species_id='unknown',box_source='assistant_assisted_draft',assist_method=proposal.pop('assist_method'),human_approval_inherited=False,**proposal)
                boxes.append(dict(bbox=[x*row['width'],y*row['height'],(r-x)*row['width'],(b-y)*row['height']],box_source='assistant_assisted_draft',attributes=attrs))
            fallback=False
            if not boxes and row['boxes']:
                fallback=True
                boxes=[dict(bbox=b['bbox'],box_source='assistant_assisted_draft',attributes=dict(box_review_status='pending',species_review_status='unreviewed',species_id='unknown',assist_method='reference_fallback_no_independent_confirmation',human_approval_inherited=False)) for b in row['boxes']]
            write_json(output/f'{row["review_id"]}.json',dict(review_id=row['review_id'],preview_sha256=row['preview_sha256'],boxes=boxes,reference_fallback=fallback,missing_blue=not boxes,policy=POLICY))
        print(f'GPU assisted {min(start+len(chunk),len(missing))}/{len(missing)} uncached representatives',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('root');parser.add_argument('selection');parser.add_argument('output');parser.add_argument('--batch-size',type=int,default=4);args=parser.parse_args();suggest(args.root,args.selection,args.output,args.batch_size)

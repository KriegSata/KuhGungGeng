"""Generate resumable, unapproved box drafts and compact human-review packets."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import html
import json
import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, indent=2), encoding='utf-8')
    temporary.replace(path)


class BatchedProposer:
    """GPU batches with mixed precision and automatic smaller batches on VRAM exhaustion."""
    def __init__(self, batch_size):
        os.environ['YOLO_OFFLINE']='true'
        os.environ['YOLO_AUTOINSTALL']='false'
        import torch
        from backend.crab_guard import CONFIG, LocalCrabDetector
        config=json.loads(CONFIG.read_text(encoding='utf-8'))
        detector=LocalCrabDetector(config)
        self.model,self.device,self.config=detector.model,detector.device,config
        self.batch_size=batch_size
        self.half=torch.cuda.is_available()
        # Model identity remains compatible with earlier serial checkpoints; each new record
        # additionally identifies the batched inference policy used to produce its boxes.
        self.metadata=dict(checkpoint_sha256=digest(CONFIG.parent/'models/yoloe-26m-seg.pt'),
                           prompts_sha256=digest(CONFIG.parent/'crab-prompts.npz'),configuration=config,
                           device=self.device,note='Raw detector proposals only; no crop verification or species classification')
        self.inference_policy=dict(batch_size=batch_size,half=self.half,rect=False,
                                   primary_size=config['proposal_image_size'],retry_size=config['proposal_retry_image_size'])

    def _predict(self, images, size):
        import torch
        try:
            with torch.inference_mode():
                results=self.model.predict(source=images,imgsz=size,device=self.device,half=self.half,
                                           batch=len(images),rect=False,conf=self.config['proposal_confidence'],
                                           iou=self.config['proposal_iou'],agnostic_nms=True,verbose=False)
            return [[(list(map(float,b)),float(s)) for b,s in zip(result.boxes.xyxy.tolist(),result.boxes.conf.tolist())]
                    if result.boxes is not None else [] for result in results]
        except torch.cuda.OutOfMemoryError:
            if len(images)==1:
                raise
            torch.cuda.empty_cache()
            middle=len(images)//2
            return self._predict(images[:middle],size)+self._predict(images[middle:],size)

    def predict_many(self, images):
        result=self._predict(images,self.config['proposal_image_size'])
        missing=[i for i,boxes in enumerate(result) if not boxes]
        if missing and self.config['proposal_retry_image_size']!=self.config['proposal_image_size']:
            retries=self._predict([images[i] for i in missing],self.config['proposal_retry_image_size'])
            for i,boxes in zip(missing,retries,strict=True):
                result[i]=boxes
        return result


def generate(collection, source_root, reuse_packet, reuse_annotations, output, proposer, model_metadata):
    """Keep full-resolution coordinates; JPEGs are review previews, not training images."""
    source_root = source_root.resolve(strict=True)
    if output.resolve().is_relative_to(source_root):
        raise ValueError('Review output must be outside original photos')
    expected = json.loads((collection.parent / 'summary.json').read_text(encoding='utf-8'))['collection_sha256']
    if digest(collection) != expected:
        raise ValueError('Collection checksum mismatch')
    rows = [json.loads(s) for s in collection.read_text(encoding='utf-8').splitlines() if s.strip()]
    if len({r['asset_id'] for r in rows}) != len(rows) or len({r['review_id'] for r in rows}) != len(rows):
        raise ValueError('Collection identities must be unique')
    mapping_path = reuse_packet / 'image-mapping.jsonl'
    prior_mapping = [json.loads(s) for s in mapping_path.read_text(encoding='utf-8').splitlines() if s.strip()]
    prior_coco = json.loads(reuse_annotations.read_text(encoding='utf-8'))
    by_name = {i['file_name']: i for i in prior_coco['images']}
    prior_boxes = defaultdict(list)
    for a in prior_coco['annotations']:
        prior_boxes[a['image_id']].append(a)
    prior = {r['asset_id']: (n, r, by_name[r['file_name']]) for n, r in enumerate(prior_mapping, 1)}
    if not set(prior) <= {r['asset_id'] for r in rows}:
        raise ValueError('Prior packet has images outside this collection')
    config = dict(schema_version='shellfie.bulk-review.v1', collection_sha256=expected,
                  source_root=str(source_root), reuse_mapping_sha256=digest(mapping_path),
                  reuse_annotations_sha256=digest(reuse_annotations), model=model_metadata,
                  preview_max_edge=1280, preview_quality=90, image_count=len(rows),
                  source_file_count=sum(len(r.get('aliases', [r])) for r in rows),
                  coordinates='EXIF-oriented full-resolution pixels; previews are resized', training_ready=False)
    if output.exists():
        if not (output / 'run.json').is_file() or json.loads((output / 'run.json').read_text(encoding='utf-8')) != config:
            raise ValueError('Existing output does not match this run configuration')
    else:
        output.mkdir(parents=True)
        write_json(output / 'run.json', config)
    for folder in ['records', 'images']:
        (output / folder).mkdir(exist_ok=True)
    predictions={}
    for number, row in enumerate(rows, 1):
        source = (source_root / row['source']).resolve(strict=True)
        if not source.is_relative_to(source_root) or digest(source) != row['sha256']:
            raise ValueError(f"Changed/unsafe source: {row['review_id']}")
        record_path = output / 'records' / (row['asset_id'] + '.json')
        preview_path = output / 'images' / (row['asset_id'] + '.jpg')
        if record_path.exists():
            cached = json.loads(record_path.read_text(encoding='utf-8'))
            if (cached['source_sha256'] != row['sha256'] or cached['number'] != number or
                    cached['review_id'] != row['review_id'] or digest(preview_path) != cached['preview_sha256']):
                raise ValueError('Cached draft does not match collection/preview')
            if number % 100 == 0:
                print(f'Resumed {number}/{len(rows)}', flush=True)
            continue
        with Image.open(source) as original:
            image = ImageOps.exif_transpose(original).convert('RGB')
            image.load()
        if image.size != (row['width'], row['height']):
            raise ValueError('Source dimensions differ from oriented inventory')
        boxes, old_number = [], None
        if row['asset_id'] in prior:
            old_number, old_row, old_image = prior[row['asset_id']]
            if (old_row['source_sha256'] != row['sha256'] or
                    (old_image['width'], old_image['height']) != image.size or
                    digest(reuse_packet / 'images' / old_row['file_name']) != old_row['prepared_sha256']):
                raise ValueError('Prior packet differs from source identity/dimensions')
            for a in prior_boxes[old_image['id']]:
                boxes.append(dict(bbox=a['bbox'], score=a.get('score'),
                                  prior_annotation_id=a['id'], box_source='preserved_96_image_revision',
                                  attributes=a.get('attributes', {})))
        else:
            if hasattr(proposer,'predict_many') and row['asset_id'] not in predictions:
                batch_rows,batch_images=[],[]
                for candidate in rows[number-1:]:
                    if candidate['asset_id'] in prior or (output/'records'/(candidate['asset_id']+'.json')).exists():
                        continue
                    candidate_path=(source_root/candidate['source']).resolve(strict=True)
                    if not candidate_path.is_relative_to(source_root) or digest(candidate_path)!=candidate['sha256']:
                        raise ValueError('Changed/unsafe batch source')
                    with Image.open(candidate_path) as original:
                        candidate_image=ImageOps.exif_transpose(original).convert('RGB')
                        candidate_image.load()
                    if candidate_image.size!=(candidate['width'],candidate['height']):
                        raise ValueError('Batch source dimensions differ from inventory')
                    batch_rows.append(candidate)
                    batch_images.append(candidate_image)
                    if len(batch_rows)==proposer.batch_size:
                        break
                results=proposer.predict_many(batch_images)
                if len(results)!=len(batch_rows):
                    raise ValueError('Batch result count differs from input')
                predictions.update((r['asset_id'],result) for r,result in zip(batch_rows,results,strict=True))
            proposals=predictions.pop(row['asset_id']) if hasattr(proposer,'predict_many') else proposer(image)
            for bounds, score in proposals:
                if len(bounds) != 4 or not all(math.isfinite(v) for v in [*bounds, score]) or not 0 <= score <= 1:
                    raise ValueError('Invalid detector output')
                x1, y1, x2, y2 = bounds
                x1, y1, x2, y2 = max(0, x1), max(0, y1), min(image.width, x2), min(image.height, y2)
                if x1 < x2 and y1 < y2:
                    boxes.append(dict(bbox=[x1, y1, x2-x1, y2-y1], score=score,
                                      box_source='local_detector_draft',
                                      attributes=dict(species_id='unknown', species_review_status='unreviewed', box_review_status='pending')))
        # A detector miss is explicitly pending, never an approved negative or invented full-frame box.
        flags = set(row.get('admission_flags', []))
        if not boxes:
            flags.add('missing_box_review')
        if len(boxes) > 1:
            flags.add('multiple_boxes_review')
        for box in boxes:
            flags.update(box['attributes'].get('admission_flags', []))
        image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
        image.save(preview_path, quality=90)
        record = dict(number=number, review_id=row['review_id'], asset_id=row['asset_id'],
                      source=row['source'], source_sha256=row['sha256'],
                      width=row['width'], height=row['height'], species_hint=row.get('species_hint'),
                      preview_file='images/' + preview_path.name, preview_width=image.width, preview_height=image.height,
                      preview_sha256=digest(preview_path), previous_packet_number=old_number,
                      boxes=boxes, admission_flags=sorted(flags), review_status='unreviewed',
                      species_id=None, training_ready=False,
                      inference_policy=getattr(proposer,'inference_policy',None) if old_number is None else None)
        write_json(record_path, record)
        if number % 50 == 0 or number == len(rows):
            print(f'Generated {number}/{len(rows)}; last={row["review_id"]}; boxes={len(boxes)}', flush=True)
    print(f'Generation complete: {len(rows)} unique images; human review pending.', flush=True)


def review_box_layers(row):
    """Reference boxes have their own labels and never become annotation candidates."""
    for index, box in enumerate(row.get('reference_boxes', []), 1):
        yield box, f'R{index}', '#ff9300', 1
    for index, box in enumerate(row['boxes']):
        source = box['box_source']
        color = ('#1264db' if source.startswith('assistant_') else
                 '#17a56e' if source == 'preserved_96_image_revision' else '#ff9300')
        letter = chr(65+index) if index < 26 else str(index+1)
        yield box, letter, color, 3


def render_pdf(rows, output, pdf_path):
    """Six photos/page with stable EXP IDs, flags and box letters; bounded packet memory."""
    font_path = Path('C:/Windows/Fonts/arial.ttf')
    font = ImageFont.truetype(str(font_path), 22) if font_path.exists() else ImageFont.load_default(size=22)
    small = ImageFont.truetype(str(font_path), 17) if font_path.exists() else ImageFont.load_default(size=17)
    sheets = []
    try:
        for start in range(0, len(rows), 6):
            sheet = Image.new('RGB', (1200, 1560), '#f4f6f8')
            draw = ImageDraw.Draw(sheet)
            assisted = any(row.get('review_mode') == 'assisted' for row in rows)
            legend = ('BOX REVIEW | BLUE A/B: review drafts | ORANGE R1/R2: reference only' if assisted else
                      'BOX REVIEW | orange: model | blue: assistant | green: prior | drafts need review')
            draw.text((15, 10), legend, font=font, fill='#17212b')
            for offset, row in enumerate(rows[start:start+6]):
                left, top = (offset % 2)*600+12, (offset//2)*500+55
                old = f' | old packet #{row["previous_packet_number"]}' if row['previous_packet_number'] else ''
                if any(b['box_source']=='assistant_visual_draft' for b in row['boxes']):
                    old = ' | ASSISTANT DRAWN'
                elif row.get('review_mode') == 'assisted':
                    old = ' | ASSISTED DRAFT'
                if row.get('grouped_copies'):
                    old += f' | +{row["grouped_copies"]} copies'
                draw.text((left, top), f'{row["review_id"]} | {len(row["boxes"])} boxes{old}', font=font, fill='#17212b')
                draw.text((left, top+27), 'Species HINT: ' + (row['species_hint'] or 'unknown'), font=small, fill='#17212b')
                flags = [f for f in row['admission_flags'] if f != 'capture_group_not_recorded']
                if not row['boxes']:
                    label = ('UNRESOLVED CROWD: count/boxes pending; keep or exclude' if
                             any(f.startswith('CROWD:') for f in flags) else
                             'MISSING BOX: draw/correct; NOT a negative')
                else:
                    label = ', '.join(flags)[:66]
                draw.text((left, top+49), label, font=small, fill='#b32222')
                with Image.open(output / row['preview_file']) as source:
                    preview = ImageOps.contain(source.convert('RGB'), (574, 410))
                x, y = left+(574-preview.width)//2, top+76+(410-preview.height)//2
                sheet.paste(preview, (x, y))
                for box, letter, color, line_width in review_box_layers(row):
                    bx, by, bw, bh = box['bbox']
                    sx, sy = preview.width/row['width'], preview.height/row['height']
                    bounds = [x+bx*sx, y+by*sy, x+(bx+bw)*sx, y+(by+bh)*sy]
                    draw.rectangle(bounds, outline=color, width=line_width)
                    draw.text((bounds[0], max(y, bounds[1]-20)), letter, font=small, fill=color, stroke_width=1)
            sheets.append(sheet)
        sheets[0].save(pdf_path, save_all=True, append_images=sheets[1:], resolution=120)
    finally:
        for sheet in sheets:
            sheet.close()


def starter_review(output, rows):
    selected=rows[:12]
    records_hash=hashlib.sha256(json.dumps(selected,sort_keys=True).encode()).hexdigest()
    path=output/'start-here-12.pdf'
    binding_path=output/'starter-review-session.json'
    if path.exists():
        binding=json.loads(binding_path.read_text(encoding='utf-8'))
        if binding['records_sha256']!=records_hash or binding['pdf_sha256']!=digest(path):
            raise ValueError('Starter review changed; preserve the version already sent to the user')
    else:
        render_pdf(selected,output,path)
        write_json(binding_path,dict(status='pending_human_review',records_sha256=records_hash,pdf_sha256=digest(path),
                                     review_ids=[r['review_id'] for r in selected],approved_boxes=0,approved_species=0))


def render_cached_pdf(rows, output, path):
    """Compile completed packets during detection; reuse identical PDFs at final assembly."""
    records_hash=hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()
    binding_path=path.with_suffix('.manifest.json')
    if path.exists():
        binding=json.loads(binding_path.read_text(encoding='utf-8'))
        if binding['records_sha256']!=records_hash or binding['pdf_sha256']!=digest(path):
            raise ValueError('Compiled packet differs from its bound records/PDF')
        return
    render_pdf(rows,output,path)
    write_json(binding_path,dict(records_sha256=records_hash,pdf_sha256=digest(path)))


def compile_review(output, packet_size=120):
    if not 6 <= packet_size <= 120:
        raise ValueError('Packet size must be between 6 and 120')
    config = json.loads((output/'run.json').read_text(encoding='utf-8'))
    rows = sorted((json.loads(p.read_text(encoding='utf-8')) for p in (output/'records').glob('*.json')), key=lambda r:r['number'])
    if len(rows) != config['image_count'] or [r['number'] for r in rows] != list(range(1,len(rows)+1)):
        raise ValueError('Generation is incomplete; resume it before compiling')
    for row in rows:
        if digest(output/row['preview_file']) != row['preview_sha256']:
            raise ValueError('Preview checksum mismatch')
    # Source COCO uses EXIF-oriented native dimensions; review COCO uses prepared JPEG dimensions.
    native = dict(info=dict(description='UNREVIEWED boxes; EXIF-oriented original-source coordinates',
                            source_root=config['source_root'], training_ready=False),
                  images=[], annotations=[], categories=[dict(id=1,name='crab')])
    preview_coco = dict(info=dict(description='UNREVIEWED review JPEG coordinates; resized previews, not training exports'),
                        images=[], annotations=[], categories=[dict(id=1,name='crab')])
    import copy
    for row in rows:
        native['images'].append(dict(id=row['number'], file_name=row['source'], width=row['width'],height=row['height'],
                                     asset_id=row['asset_id'],review_id=row['review_id'],sha256=row['source_sha256']))
        preview_coco['images'].append(dict(id=row['number'],file_name=Path(row['preview_file']).name,
                                          width=row['preview_width'],height=row['preview_height']))
        for box in row['boxes']:
            a=dict(id=len(native['annotations'])+1,image_id=row['number'],category_id=1,
                   bbox=box['bbox'],area=box['bbox'][2]*box['bbox'][3],iscrowd=0,segmentation=[],
                   attributes=dict(box['attributes'],species_id='unknown',species_review_status='unreviewed',box_review_status='pending'),
                   box_source=box['box_source'])
            if box.get('score') is not None:
                a['score']=box['score']
            native['annotations'].append(a)
            b=copy.deepcopy(a)
            sx,sy=row['preview_width']/row['width'],row['preview_height']/row['height']
            b['bbox']=[v*scale for v,scale in zip(a['bbox'],[sx,sy,sx,sy])]
            b['area']=b['bbox'][2]*b['bbox'][3]
            preview_coco['annotations'].append(b)
    write_json(output/'draft-coco-native.json',native)
    write_json(output/'draft-coco-review.json',preview_coco)
    (output/'image-mapping.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows),encoding='utf-8')
    fields=['review_id','asset_id','species_hint','species_id','crab_presence','box_review_status','species_review_status','reviewer','notes']
    # Never overwrite human responses when recompiling derived PDFs.
    if not (output/'human-review.csv').exists():
        with (output/'human-review.csv').open('w',encoding='utf-8',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=fields)
            writer.writeheader()
            writer.writerows(dict(review_id=r['review_id'],asset_id=r['asset_id'],species_hint=r['species_hint'],
                                  box_review_status='pending',species_review_status='unreviewed') for r in rows)
    pdfs=output/'pdfs'
    pdfs.mkdir(exist_ok=True)
    grouped=defaultdict(list)
    for row in rows:
        grouped[row['species_hint'] or 'unknown'].append(row)
    packets=[]
    for species,group in sorted(grouped.items()):
        for start in range(0,len(group),packet_size):
            chunk=group[start:start+packet_size]
            name=f'{species}-{start//packet_size+1:02d}.pdf'
            render_cached_pdf(chunk,output,pdfs/name)
            packets.append(dict(file='pdfs/'+name,species_hint=species,images=len(chunk),
                                first_id=chunk[0]['review_id'],last_id=chunk[-1]['review_id'],sha256=digest(pdfs/name)))
            print(f'Compiled {name}: {len(chunk)} images',flush=True)
    missing=[r for r in rows if not r['boxes']]
    missing_packets=[]
    for start in range(0,len(missing),packet_size):
        chunk=missing[start:start+packet_size]
        name=f'missing-boxes-{start//packet_size+1:02d}.pdf'
        render_cached_pdf(chunk,output,pdfs/name)
        missing_packets.append(dict(file='pdfs/'+name,images=len(chunk),sha256=digest(pdfs/name)))
        print(f'Compiled {name}: {len(chunk)} missing-box review cases',flush=True)
    write_json(output/'missing-box-review.json',[dict(review_id=r['review_id'],source=r['source'],species_hint=r['species_hint']) for r in missing])
    fields2=['review_id','asset_id','species_hint','box_count','previous_packet_number','admission_flags']
    with (output/'review-index.csv').open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields2)
        writer.writeheader()
        writer.writerows(dict(review_id=r['review_id'],asset_id=r['asset_id'],species_hint=r['species_hint'],box_count=len(r['boxes']),
                              previous_packet_number=r['previous_packet_number'],admission_flags=';'.join(r['admission_flags'])) for r in rows)
    starter_review(output,rows)
    policies=Counter('preserved_prior_revision' if r['previous_packet_number'] else
                     'batched_fp16' if r.get('inference_policy',{} ) and r['inference_policy'].get('half') else
                     'serial_original' for r in rows)
    report=dict(images=len(rows),source_files_including_aliases=config['source_file_count'],draft_boxes=len(native['annotations']),
                images_with_boxes=len(rows)-len(missing),images_without_boxes=len(missing),
                multi_box_images=sum(len(r['boxes'])>1 for r in rows),preserved_prior_images=sum(r['previous_packet_number'] is not None for r in rows),
                species_counts=dict(Counter(r['species_hint'] for r in rows)),pdf_packets=packets,missing_box_packets=missing_packets,
                native_annotations_sha256=digest(output/'draft-coco-native.json'),review_annotations_sha256=digest(output/'draft-coco-review.json'),
                inference_policy_images=dict(policies),starter_pdf_sha256=digest(output/'start-here-12.pdf'),
                collection_sha256=config['collection_sha256'],human_reviewed_images=0,training_ready=False,
                note='All unique images processed; misses remain pending. Previews are for review only. No training or split assignment.')
    write_json(output/'summary.json',report)
    links='\n'.join(f'<li><a href="{p["file"]}">{html.escape(p["species_hint"])}: {p["first_id"]}–{p["last_id"]}</a> ({p["images"]} photos)</li>' for p in packets)
    missing_links=''.join(f'<li><a href="{p["file"]}">Missing boxes: packet {i}</a> ({p["images"]} photos)</li>' for i,p in enumerate(missing_packets,1))
    (output/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>Crab box verification</title>'
        '<style>body{font:18px system-ui;max-width:1050px;margin:40px auto;padding:0 20px}li{margin:10px 0}</style>'
        '<h1>Human verification required</h1>'
        f'<p>{len(rows):,} unique photos; {len(native["annotations"]):,} draft boxes; {len(missing):,} photos without a detected box.</p>'
        '<p>Verify each species hint and every crab/box, including legs and claws. Orange: detector draft; green: preserved prior revision. '
        'An empty draft is not a negative. Report corrections using EXP IDs and box letters. Old packet numbers are printed for the earlier 96 photos.</p>'
        '<p><strong>Start with <a href="start-here-12.pdf">the first 12 images</a></strong> (two pages), then continue the species packets below. '
        'EXP IDs are the full-collection IDs and differ from the old 96-image packet numbers.</p>'
        '<p>Record box and species decisions separately in <a href="human-review.csv">human-review.csv</a>. '
        'Use user_reviewed for confirmed species; do not claim expert review. Pending entries remain unapproved. '
        'For an approved negative explicitly set crab_presence=false after inspection. '
        'For an unknown crab retain its box and enter species_id=unknown.</p>'
        '<p><a href="review-index.csv">All-image index and flags</a> · <a href="missing-box-review.json">Missing-box queue</a></p>'
        '<h2>Missing boxes: annotate these cases</h2><ul>'+missing_links+'</ul>'
        '<h2>All images by species hint</h2><ul>'+links+'</ul>',encoding='utf-8')
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    gen=sub.add_parser('generate')
    for name in ['collection','source_root','reuse_packet','reuse_annotations','output']:
        gen.add_argument(name,type=Path)
    gen.add_argument('--batch-size',type=int,choices=range(1,17),default=1)
    comp=sub.add_parser('compile')
    comp.add_argument('output',type=Path)
    comp.add_argument('--packet-size',type=int,default=120)
    args=parser.parse_args()
    if args.command=='generate':
        if args.batch_size>1:
            proposer=BatchedProposer(args.batch_size)
            metadata=proposer.metadata
        else:
            from ml.prepare_review import draft_detector
            proposer,metadata=draft_detector()
        generate(args.collection,args.source_root,args.reuse_packet,args.reuse_annotations,args.output,proposer,metadata)
    else:
        report=compile_review(args.output,args.packet_size)
        print(json.dumps({k:v for k,v in report.items() if k!='pdf_packets'},indent=2))


if __name__=='__main__':
    main()

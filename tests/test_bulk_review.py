import csv
import json

from PIL import Image
from PIL.PdfParser import PdfParser
import pytest

from ml.bulk_review import compile_review, digest, generate, write_json
from ml.inventory_photos import write_inventory
from ml.prepare_review import stage


def setup_collection(tmp_path, image_size=(160,80)):
    source=tmp_path/'source'
    source.mkdir()
    for name,color in [('a','green'),('b','red'),('c','blue')]:
        Image.new('RGB',image_size,color).save(source/(name+'.jpg'))
    inventory=tmp_path/'inventory'
    write_inventory(source,inventory)
    rows=[json.loads(s) for s in (inventory/'inventory.jsonl').read_text().splitlines()]
    rows.sort(key=lambda r:r['source'])
    priority=tmp_path/'priority'
    priority.mkdir()
    (priority/'inventory.jsonl').write_text(json.dumps(rows[0])+'\n')
    write_json(priority/'summary.json',dict(source_root=str(source),images=1,manifest_sha256=digest(priority/'inventory.jsonl')))
    packet=tmp_path/'packet'
    stage(priority,packet,proposer=lambda image:[([4,2,30,18],.7)])
    coco=json.loads((packet/'draft-coco.json').read_text())
    coco['annotations'][0]['attributes']['admission_flags']=['test_pending_use']
    write_json(packet/'revision.json',coco)
    collection=tmp_path/'collection'
    collection.mkdir()
    for number,row in enumerate(rows,1):
        row.update(review_id=f'EXP-{number:05d}',species_hint='test-species',aliases=[dict(asset_id=row['asset_id'])])
    path=collection/'curation.jsonl'
    path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    write_json(collection/'summary.json',dict(collection_sha256=digest(path)))
    return path,source,packet,packet/'revision.json',tmp_path/'output'


def test_bulk_resume_preserves_prior_drafts_and_misses_are_not_negatives(tmp_path):
    args=setup_collection(tmp_path)
    called=[]
    def proposer(image):
        called.append(1)
        return [([-10,3,200,70],.6)] if image.getpixel((0,0))[0]>100 else []
    generate(*args,proposer,{'model':'fixture'})
    assert len(called)==2  # prior corrected image was not inferred again
    generate(*args,lambda image:pytest.fail('cached images must not be inferred'),{'model':'fixture'})
    records=sorted((json.loads(p.read_text()) for p in (args[-1]/'records').glob('*.json')),key=lambda r:r['number'])
    assert records[0]['previous_packet_number']==1
    assert records[0]['boxes'][0]['bbox']==[4,2,26,16]
    assert 'test_pending_use' in records[0]['admission_flags']
    assert records[1]['boxes'][0]['bbox']==[0,3,160,67]
    assert records[2]['boxes']==[] and 'missing_box_review' in records[2]['admission_flags']
    assert all(r['review_status']=='unreviewed' and not r['training_ready'] for r in records)


def test_compilation_retains_native_geometry_and_preserves_human_csv(tmp_path,monkeypatch):
    args=setup_collection(tmp_path)
    generate(*args,lambda image:[],{'model':'fixture'})
    report=compile_review(args[-1],6)
    assert report['images']==3 and report['images_without_boxes']==2 and report['preserved_prior_images']==1
    assert report['human_reviewed_images']==0 and not report['training_ready']
    assert len(report['missing_box_packets'])==1
    native=json.loads((args[-1]/'draft-coco-native.json').read_text())
    assert native['annotations'][0]['bbox']==[4,2,26,16]
    assert native['annotations'][0]['attributes']['species_id']=='unknown'
    with (args[-1]/'human-review.csv').open() as f:
        assert all(r['box_review_status']=='pending' for r in csv.DictReader(f))
    pdf=PdfParser(filename=str(args[-1]/report['pdf_packets'][0]['file']))
    assert len(pdf.pages)==1
    pdf.close()
    (args[-1]/'human-review.csv').write_text('human input must survive recompilation')
    monkeypatch.setattr('ml.bulk_review.render_pdf',lambda *a,**kw:pytest.fail('unchanged PDF must be reused'))
    compile_review(args[-1],6)
    assert (args[-1]/'human-review.csv').read_text()=='human input must survive recompilation'


def test_review_preview_scaling_does_not_change_native_boxes(tmp_path):
    args=setup_collection(tmp_path,image_size=(1600,800))
    generate(*args,lambda image:[],{'model':'fixture'})
    compile_review(args[-1],6)
    native=json.loads((args[-1]/'draft-coco-native.json').read_text())
    preview=json.loads((args[-1]/'draft-coco-review.json').read_text())
    assert native['images'][0]['width']==1600 and preview['images'][0]['width']==1280
    assert native['annotations'][0]['bbox']==[4,2,26,16]
    assert preview['annotations'][0]['bbox']==pytest.approx([3.2,1.6,20.8,12.8])


def test_batched_generation_associates_predictions_with_each_source(tmp_path):
    args=setup_collection(tmp_path)
    class Batch:
        batch_size=8
        inference_policy={'half':True,'batch_size':8}
        calls=[]
        def predict_many(self,images):
            self.calls.append(len(images))
            return [[([10,10,40,40],.6)] if image.getpixel((0,0))[0]>100 else [] for image in images]
    proposer=Batch()
    generate(*args,proposer,{'model':'fixture'})
    records=sorted((json.loads(p.read_text()) for p in (args[-1]/'records').glob('*.json')),key=lambda r:r['number'])
    assert proposer.calls==[2]
    assert records[0]['previous_packet_number']==1
    assert records[1]['boxes'][0]['bbox']==[10,10,30,30]
    assert records[2]['boxes']==[]
    assert records[1]['inference_policy']==proposer.inference_policy


@pytest.mark.parametrize('changed',['source','collection','configuration'])
def test_bulk_resume_rejects_changed_inputs(tmp_path,changed):
    args=setup_collection(tmp_path)
    generate(*args,lambda image:[],{'model':'fixture'})
    metadata={'model':'fixture'}
    if changed=='source':
        (args[1]/'a.jpg').write_bytes(b'changed')
    elif changed=='collection':
        args[0].write_text(args[0].read_text()+' ')
    else:
        metadata={'model':'different'}
    with pytest.raises(ValueError):
        generate(*args,lambda image:[],metadata)

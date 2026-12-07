import hashlib
import json
from pathlib import Path

from PIL import Image
import pytest

from ml.prepare_reviewed_training import select_reviewed, group_and_assign, export


def row(n, creator='user_in_chat'):
    return dict(review_id=f'EXP-{n:05}',asset_id=f'asset-{n}',sha256=hashlib.sha256(str(n).encode()).hexdigest(),
                source=f'{n}.jpg',width=100,height=80,aliases=[],creator=creator,split='unassigned',
                user_training_permission=True,provenance_event_id='permission',source_evidence=[])


def coco(rows):
    return dict(images=[dict(id=i,review_id=r['review_id'],sha256=r['sha256'],width=100,height=80) for i,r in enumerate(rows)],
                annotations=[dict(id=i,image_id=i,bbox=[5,10,70,60],attributes=dict(box_review_status='reviewed',
                                  species_review_status='user_reviewed',species_id='portunus-pelagicus')) for i in range(len(rows))])


def state():
    return dict(excluded_review_ids=[],review_deduplication=dict(deferred_duplicate_review_ids=[]))


def test_held_excluded_and_deferred_never_become_negative_or_inherit_approval():
    rows=[row(i) for i in range(5)]
    s=state();s.update(part_or_molt_training_use_pending=['EXP-00001'],excluded_review_ids=['EXP-00002'])
    s['review_deduplication']['deferred_duplicate_review_ids']=['EXP-00003']
    c=coco(rows);c['annotations'][4]['attributes']['box_review_status']='pending'
    chosen,decisions=select_reviewed(rows,c,s)
    assert [r['review_id'] for r in chosen]==['EXP-00000']
    assert [r['decision'] for r in decisions]==['admitted','held_for_training_suitability','excluded_by_user','deferred_copy_unreviewed','held_incomplete_annotation']
    assert not any(r['use_as_negative'] for r in decisions)
    assert chosen[0]['objects'][0]['bbox_xyxy']==[.05,.125,.75,.875]


def test_empty_geometry_and_instance_completeness_are_not_admitted():
    rows=[row(0),row(1)];c=coco(rows);c['annotations']=c['annotations'][:1]
    c['annotations'][0]['attributes']['instance_completeness_admission_pending']=True
    chosen,decisions=select_reviewed(rows,c,state())
    assert not chosen
    assert {r['decision'] for r in decisions}=={'held_for_training_suitability','held_incomplete_annotation'}


def test_object_level_suitability_flags_hold_even_when_main_queue_omits_them():
    rows=[row(0)];c=coco(rows)
    c['annotations'][0]['attributes']['admission_flags']=['photo_of_photo_use_review','assistant_box_extent_review']
    chosen,decisions=select_reviewed(rows,c,state())
    assert not chosen
    assert decisions[0]['reasons']==['object_flag:photo_of_photo_use_review']


def test_normalization_bounds_roundoff_but_rejects_actual_outside_geometry():
    rows=[row(0)];c=coco(rows);c['annotations'][0]['bbox']=[10,0,90.00000000000001,80]
    chosen,_=select_reviewed(rows,c,state())
    assert chosen[0]['objects'][0]['bbox_xyxy']==[.1,0,1,1]
    c['annotations'][0]['bbox'][2]=90.01
    with pytest.raises(ValueError,match='geometry'):
        select_reviewed(rows,c,state())


def documented(n,observer):
    r=row(n)
    r['source_evidence']=[dict(observation_group=f'obs-{n}',creator_group=observer,creator='no rights reserved')]
    return r


def test_grouping_includes_nonadmitted_bridge_and_unknown_group_stays_training():
    rows=[documented(0,'observer-a'),documented(1,'observer-a'),row(2)]
    rows[1]['canonical_rgb_sha256']=rows[2]['canonical_rgb_sha256']='same-image'
    frozen,_=group_and_assign(rows,[rows[0],rows[2]])
    assert {r['split'] for r in frozen}=={'train'}
    assert len({r['frozen_leakage_group'] for r in frozen})==1
    assert all(r.get('capture_session_id') is None for r in frozen)


def test_cc0_attribution_is_not_an_author_and_near_hashes_protect_exposure():
    rows=[documented(0,'observer-a'),documented(1,'observer-b')]
    frozen,_=group_and_assign(rows,rows)
    assert len({r['frozen_leakage_group'] for r in frozen})==2
    rows[0]['perceptual_hash']='0000000000000000'
    ref=dict(row(9),perceptual_hash='000000000000000f')
    frozen,_=group_and_assign(rows,rows,references=[ref])
    assert frozen[0]['split']=='train'
    assert 'historical_exposure_or_previous_qa' in frozen[0]['train_only_reasons']
    assert frozen[1]['train_only_reasons']==[]


def test_existing_anchor_and_verified_deferred_edges_preserve_training():
    rows=[documented(1,'observer-a'),documented(2,'observer-b')]
    anchor=dict(row(3),split='train',canonical_rgb_sha256='anchor')
    rows[1]['canonical_rgb_sha256']='anchor'
    frozen,_=group_and_assign(rows,rows,anchors=[anchor],duplicate_edges=[('EXP-00001','EXP-00002')])
    assert {r['split'] for r in frozen}=={'train'}
    assert len({r['frozen_leakage_group'] for r in frozen})==1


def make_frozen(tmp_path):
    root=tmp_path/'originals';root.mkdir();frozen=tmp_path/'frozen';frozen.mkdir()
    rows=[]
    for i,split in enumerate(['train','validation','calibration','test']):
        p=root/f'{i}.jpg';Image.new('RGB',(100,80),(50,100,10)).save(p)
        r=row(i);r.update(source_root=str(root),sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                         frozen_leakage_group=f'g-{i}',split=split,verification_status='reviewed',training_rights=True,
                         objects=[dict(object_id=f'object-{i}',bbox_xyxy=[.1,.1,.9,.9],species_id='portunus-pelagicus',
                                       box_review_status='reviewed',species_review_status='user_reviewed')])
        rows.append(r)
    manifest=frozen/'frozen.jsonl';manifest.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    (frozen/'readiness.json').write_text(json.dumps(dict(frozen_manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest())))
    return frozen,rows


def test_export_omits_sealed_pixels_preserves_full_crop_and_single_detector_class(tmp_path):
    frozen,_=make_frozen(tmp_path)
    out=tmp_path/'export';report=export(frozen,out)
    assert report['images']==report['objects']==2
    assert report['source_checksums_verified']==4
    assert len(list((out/'classification').rglob('*.jpg')))==2
    assert not (out/'classification/test').exists() and not (out/'detection/images/test').exists()
    assert not list(out.rglob('data.yaml'))
    assert (out/'detection/labels/train/asset-0.txt').read_text().startswith('0 0.50000000 0.50000000')
    with Image.open(out/'classification/train/portunus-pelagicus/object-0.jpg') as im:
        assert im.size==(256,256)
    with pytest.raises(ValueError,match='exists'):
        export(frozen,out)


def test_export_fails_changed_sources_and_cross_split_groups_before_writing(tmp_path):
    frozen,rows=make_frozen(tmp_path)
    (Path(rows[0]['source_root'])/'0.jpg').write_bytes(b'changed')
    with pytest.raises(ValueError,match='Source checksum'):
        export(frozen,tmp_path/'export')
    assert not (tmp_path/'export').exists()
    rows[1]['frozen_leakage_group']=rows[0]['frozen_leakage_group']
    manifest=frozen/'frozen.jsonl';manifest.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    (frozen/'readiness.json').write_text(json.dumps(dict(frozen_manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest())))
    with pytest.raises(ValueError,match='Leakage group'):
        export(frozen,tmp_path/'export')


def test_reuse_requires_matching_source_species_geometry_and_checksums(tmp_path):
    frozen,rows=make_frozen(tmp_path)
    first=tmp_path/'first';export(frozen,first)
    reused=export(frozen,tmp_path/'second',reuse_export=first)
    assert reused['reused_unchanged_images']==2
    (first/'detection/images/train/asset-0.jpg').write_bytes(b'changed')
    with pytest.raises(ValueError,match='checksum changed'):
        export(frozen,tmp_path/'third',reuse_export=first)

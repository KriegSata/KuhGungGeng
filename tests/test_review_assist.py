import cv2
import numpy as np
import pytest

from ml.review_assist import pixel_agreement, register_pair, transfer_boxes, variant


def scene(seed=9):
    rng=np.random.default_rng(seed)
    image=rng.integers(0,256,(180,260,3),dtype=np.uint8)
    return cv2.GaussianBlur(image,(7,7),0)


def spec(rotation=0,mirror=False,crop=1.):
    return dict(rotation=rotation,mirror=mirror,crop=crop)


def test_rotated_mirrored_resized_photo_is_verified():
    reference=scene()
    query,_=variant(reference,1,True)
    query=cv2.resize(query,(360,520))
    match=register_pair(query,reference,spec(1,True),spec(),allow_registration=False)
    assert match and match['method']=='dihedral_pixel_match'


def test_similar_colors_or_blank_background_cannot_establish_duplicates():
    assert not pixel_agreement(scene(1),scene(2))['accepted']
    assert not pixel_agreement(np.full((180,260,3),255,np.uint8),np.full((180,260,3),255,np.uint8))['accepted']


def test_center_crop_can_match_reference_but_wider_view_is_not_discarded():
    reference=scene()
    query,_=variant(reference,crop=.8)
    match=register_pair(query,reference,spec(),spec(crop=.8),allow_registration=False)
    assert match
    assert not register_pair(reference,query,spec(crop=.8),spec(),allow_registration=False)


def test_box_transfer_rotation_is_clipped_and_never_inherits_human_approval():
    _,transform=variant(scene(),1)
    boxes=[dict(id=12,bbox=[26,36,78,54],attributes={'box_review_status':'reviewed','species_id':'known'})]
    output=transfer_boxes(boxes,(260,180),(180,260),np.linalg.inv(transform))
    assert output[0]['bbox']==pytest.approx([36,156,54,78])
    assert output[0]['attributes']['box_review_status']=='pending'
    assert output[0]['attributes']['species_id']=='unknown'
    assert output[0]['attributes']['human_approval_inherited'] is False


def test_transfer_drops_boxes_outside_a_crop():
    # The target is the rightmost quarter of its reference.
    transform=np.array([[.25,0,.75],[0,1,0],[0,0,1]])
    assert transfer_boxes([{'bbox':[0,0,20,20]}],(100,100),(100,100),transform)==[]


def test_reference_boxes_have_separate_labels_and_do_not_enter_blue_candidates():
    from ml.bulk_review import review_box_layers
    row={'boxes':[{'bbox':[5,5,30,30],'box_source':'assistant_assisted_draft'}],
         'reference_boxes':[{'bbox':[0,0,50,50],'box_source':'local_detector_draft'},
                            {'bbox':[9,9,8,8],'box_source':'local_detector_draft'}]}
    layers=list(review_box_layers(row))
    assert [item[1] for item in layers]==['R1','R2','A']
    assert [item[2] for item in layers]==['#ff9300','#ff9300','#1264db']
    assert len(row['boxes'])==1


def test_part_union_is_unreviewed_and_keeps_separated_individuals_separate():
    from ml.review_assist_gpu import fragment_union_candidates
    boxes=[{'bbox':[0,0,40,40],'box_source':'assistant_assisted_draft'},
           {'bbox':[20,10,40,40],'box_source':'assistant_assisted_draft'},
           {'bbox':[100,0,20,20],'box_source':'assistant_assisted_draft'}]
    result=fragment_union_candidates(boxes)
    assert len(result)==2
    merged=next(box for box in result if box['bbox']==[0,0,60,50])
    assert merged['attributes']['instance_count_review_required']
    assert merged['attributes']['box_review_status']=='pending'


def test_two_view_fusion_does_not_duplicate_the_same_prediction():
    from ml.review_assist_gpu import merge_views
    result=merge_views([{'xyxy':[.1,.1,.8,.8],'score':.8}],
                       [{'xyxy':[.12,.1,.82,.8],'score':.7}])
    assert len(result)==1 and result[0]['support']==2


def test_duplicate_deferral_keeps_conflicting_or_unverified_matches_and_never_approves():
    from ml.prepare_assisted_review import defer_duplicates
    rows=[dict(number=n,review_id=f'EXP-{n:05}') for n in [3,4,5]]
    matches={'2':dict(reference=1,species_hint_conflict=False,metrics={'accepted':True}),
             '3':dict(reference=2,species_hint_conflict=False,metrics={'accepted':True}),
             '4':dict(reference=1,species_hint_conflict=True,metrics={'accepted':True}),
             '5':dict(reference=1,species_hint_conflict=False,metrics={'accepted':False})}
    kept,deferred=defer_duplicates(rows,matches)
    assert [row['number'] for row in kept]==[4,5]
    assert deferred['3']['representative_review_id']=='EXP-00001'
    assert deferred['3']['reference_chain']==[3,2,1]
    assert deferred['3']['status']=='deferred_visual_duplicate_unreviewed'
    assert deferred['3']['human_approval_inherited'] is False
    assert deferred['3']['training_ready'] is False


def test_annotation_replacement_preserves_other_objects_and_omits_references():
    from ml.prepare_assisted_review import replace_annotations
    existing={'id':10,'image_id':1,'bbox':[1,2,3,4],
              'attributes':{'box_review_status':'reviewed','species_id':'known'}}
    coco={'images':[{'id':1},{'id':2}], 'annotations':[existing,{'id':11,'image_id':2,'bbox':[0,0,100,100]}]}
    rows=[dict(number=2,width=100,height=100,preview_width=50,preview_height=50,
               boxes=[dict(bbox=[10,20,30,40],box_source='assistant_visual_draft',
                           attributes=dict(box_review_status='pending',species_id='unknown'))],
               reference_boxes=[{'bbox':[0,0,100,100]}])]
    result=replace_annotations(coco,rows,preview=True)
    assert result['images']==coco['images']
    assert result['annotations'][0]==existing
    assert len(result['annotations'])==2
    assert result['annotations'][1]['bbox']==[5,10,15,20]
    assert coco['annotations'][1]['bbox']==[0,0,100,100]
    with pytest.raises(ValueError,match='human-approved'):
        replace_annotations(coco,[dict(rows[0],number=1)])


def test_session_replacement_preserves_unrelated_pending_packets():
    from ml.prepare_assisted_review import replace_pending
    pending=[dict(session='a.json',status='pending'),dict(session='b.json',status='pending')]
    result=replace_pending(pending,'b.json',dict(session='new.json',status='pending'))
    assert result[0]==pending[0] and result[1]['session']=='new.json'
    assert pending[1]['session']=='b.json'
    with pytest.raises(ValueError):replace_pending(pending,'missing.json',{})


def test_publish_requires_visual_inspection_before_fragment_union_is_presented():
    from ml.prepare_assisted_review import assisted_rows
    with pytest.raises(ValueError,match='Inspect every'):
        assisted_rows({'review_rows':[{'number':9}]},{},{'visually_checked':[]})


def test_new_packet_preserves_prior_duplicate_registry_without_inheriting_approval():
    from ml.prepare_assisted_review import merge_duplicate_registry
    prior={'groups':'old-groups.json','deferred_duplicate_review_ids':['EXP-06001'],
           'training_ready':False}
    merged=merge_duplicate_registry(prior,'scan.json','new-groups.json',['EXP-07001'])
    assert merged['group_records']==['old-groups.json','new-groups.json']
    assert merged['deferred_duplicate_review_ids']==['EXP-06001','EXP-07001']
    assert merged['training_ready'] is False
    assert prior['deferred_duplicate_review_ids']==['EXP-06001']
    assert merge_duplicate_registry(merged,'scan.json','new-groups.json',['EXP-07001'])==merged


def test_displayed_species_suggestion_preserves_folder_hint_and_pending_status():
    from ml.prepare_assisted_review import assisted_rows
    original=dict(number=9,review_id='EXP-00009',species_hint='scylla-serrata',
                  width=100,height=100,boxes=[],admission_flags=['missing_box_review'])
    rows=assisted_rows(dict(review_rows=[original],deferred_duplicates={}),
        {'9':dict(boxes=[dict(bbox=[1,2,30,40],box_source='assistant_assisted_draft')],reference_fallback=False)},
        dict(visually_checked=[9],species_hint_overrides={'9':'ranina-ranina'},special_use_review=[9]))
    row=rows[0]
    assert row['species_hint']=='ranina-ranina'
    assert row['folder_species_hint']==original['species_hint']=='scylla-serrata'
    attrs=row['boxes'][0]['attributes']
    assert attrs['species_id']=='unknown' and attrs['species_review_status']=='unreviewed'
    assert attrs['box_review_status']=='pending' and attrs['human_approval_inherited'] is False
    assert attrs['species_hint']=='ranina-ranina'
    assert any(flag.startswith('SPECIAL USE:') for flag in row['admission_flags'])
    assert 'missing_box_review' not in row['admission_flags']

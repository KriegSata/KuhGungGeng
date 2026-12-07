from ml.evaluate_rejection import outcome


def test_unknown_crab_box_is_allowed_but_known_species_name_is_a_failure():
    box = {'subjects': [{'species_id': None}]}
    assert outcome('unknown', [box]) == dict(named_species=[], false_public_box=False, false_species_acceptance=False)
    named = {'subjects': [{'species_id': 'mud'}]}
    assert outcome('unknown', [box, named])['false_species_acceptance'] is True
    assert outcome('unknown', [box, named])['false_public_box'] is False


def test_non_crab_public_boxes_fail_even_without_a_species_name():
    assert outcome('non-crab', [{'subjects': [{'species_id': None}]}])['false_public_box'] is True
    assert outcome('non-crab', [{'subjects': []}])['false_public_box'] is False
    assert outcome('non-crab', [{'subjects': [{'species_id': 'mud'}]}])['false_species_acceptance'] is True

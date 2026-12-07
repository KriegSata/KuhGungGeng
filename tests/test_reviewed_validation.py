import pytest
from ml.evaluate_reviewed_validation import summarize


def test_unsupported_species_are_not_reported_as_perfect_or_zero_accuracy():
    p=[dict(true_species_id='a',probabilities=[.8,.15,.05]),
       dict(true_species_id='a',probabilities=[.1,.8,.1]),
       dict(true_species_id='b',probabilities=[.3,.4,.3])]
    report=summarize(p,['a','b','c'])
    assert report['top1_correct']==2 and report['accepted']==2 and report['wrong_named']==1
    assert report['coverage']==pytest.approx(2/3) and report['selective_accuracy']==.5
    assert report['unsupported_species']==['c'] and report['macro_f1_all_eight_species'] is None
    assert report['per_species']['c']['recall'] is None
    assert report['confusion_matrix']['a']['b']==1


@pytest.mark.parametrize('vector',[[float('nan'),0],[.8,.8],[.5],[1.1,-.1]])
def test_invalid_vectors_fail(vector):
    with pytest.raises(ValueError,match='probability vector'):
        summarize([dict(true_species_id='a',probabilities=vector)],['a','b'])

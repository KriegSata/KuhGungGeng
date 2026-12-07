import numpy as np
import pytest

from ml.calibrate_reviewed import diagnostics, fit, group_weights, probabilities
from ml.evaluate_reviewed_validation import capture


def test_temperature_identity_order_and_invalid_inputs():
    scores = [[.95, .04, .01], [.1, .7, .2]]
    assert np.allclose(probabilities(scores), scores)
    assert np.all(probabilities(scores, 2).argmax(1) == [0, 1])
    assert np.all(probabilities(scores, 2).max(1) < np.max(scores, axis=1))
    for bad in [[[1.1, -.1]], [[.4, .4]], [[float('nan'), 0]], [[1]]]:
        with pytest.raises(ValueError):
            probabilities(bad)
    with pytest.raises(ValueError):
        probabilities(scores, 0)


def test_group_weights_and_fit_do_not_claim_unsupported_species():
    rows = [dict(split='calibration', frozen_leakage_group=str(i//2), true_species_id='a',
                 probabilities=[.8, .15, .05]) for i in range(12)]
    rows.append(dict(rows[0]))
    weights = group_weights(rows)
    assert weights[:2].sum()+weights[-1] == pytest.approx(1/6)
    fitted = fit(rows, ['a', 'b', 'c'])
    assert fitted['calibration_groups'] == 6
    assert fitted['unsupported_species'] == ['b', 'c']
    assert fitted['selected_thresholds']['accepted'] == 13
    assert fitted['scaled_diagnostics']['group_weighted_nll'] <= fitted['raw_diagnostics']['group_weighted_nll']
    assert fitted['guarantees_false_acceptance'] is False
    with pytest.raises(ValueError, match='calibration rows'):
        fit([dict(rows[0], split='test')], ['a', 'b', 'c'])


def test_sealed_capture_fails_before_opening_paths(tmp_path):
    with pytest.raises(ValueError, match='Only development'):
        capture(tmp_path, tmp_path/'missing.pt', tmp_path/'output', split='test')

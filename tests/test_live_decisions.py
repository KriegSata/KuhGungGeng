from dataclasses import replace

import numpy as np
import pytest

from backend.live_decisions import Evidence, FrameOrderError, LiveBusy, LivePolicy, StreamRegistry


def test_ema_uses_full_vectors_and_cached_reads_add_no_evidence():
    e = Evidence(('a', 'b', 'c'), LivePolicy())
    e.observe([.9, .08, .02], 1, 0)
    e.observe([.8, .15, .05], 2, .1)
    assert e.decision(.1)['decision'] == 'checking'
    np.testing.assert_allclose(e.ema, [.875, .0975, .0275])
    for _ in range(5):
        e.decision(.2)
    assert e.updates == 2
    e.observe([.9, .08, .02], 3, .2)
    assert e.decision(.2)['species_id'] == 'a'
    assert not e.due(4, .3) and e.due(6, .4)
    assert e.due(4, 2.3)


def test_contradiction_weak_evidence_and_staleness_immediately_hide_a_name():
    e = Evidence(('a', 'b'), LivePolicy())
    for frame in range(3):
        e.observe([.95, .05], frame, frame*.1)
    assert e.decision(.2)['species_id'] == 'a'
    e.observe([.05, .95], 3, .3)
    assert e.decision(.3)['decision'] == 'unsure' and e.decision(.3)['species_id'] is None
    assert e.updates == 1
    for frame in [4, 5]:
        e.observe([.05, .95], frame, frame*.1)
    assert e.decision(.5)['species_id'] == 'b'
    e.observe([.4, .6], 6, .6)
    assert e.decision(.6)['reason'] == 'low_confidence'
    assert e.decision(6)['reason'] == 'stale_evidence'
    e.clear('recovered_track_requires_fresh_evidence')
    assert e.decision(6)['fresh_update_count'] == 0


def test_margin_is_independent_of_top_confidence():
    e = Evidence(('a', 'b'), replace(LivePolicy(), confidence=.5, margin=.2))
    e.observe([.55, .45], 1, 0)
    assert e.decision(0)['reason'] == 'low_margin'


@pytest.mark.parametrize('values', [[1.1, -.1], [.8, .8], [.8], [float('nan'), 0], [[.9, .1]]])
def test_invalid_vectors_do_not_mutate_state(values):
    e = Evidence(('a', 'b'), LivePolicy())
    with pytest.raises(ValueError, match='probability vector'):
        e.observe(values, 1, 0)
    assert e.updates == 0 and e.ema is None


def test_duplicate_classification_update_is_rejected():
    e = Evidence(('a', 'b'), LivePolicy())
    e.observe([.9, .1], 2, 0)
    with pytest.raises(FrameOrderError):
        e.observe([.9, .1], 2, 0)
    assert e.updates == 1


def test_registry_isolates_owner_camera_model_generation_and_expires_idle_sessions():
    now = [0.]
    registry = StreamRegistry(LivePolicy(), lambda: now[0])
    generations = []
    for owner, camera in [('a', 'one'), ('b', 'one'), ('a', 'two')]:
        with registry.session(owner, camera, ('model', ('a', 'b'))) as state:
            generations.append(state.generation)
            # Registry lock is never held across inference.
            assert registry.lock.acquire(blocking=False)
            registry.lock.release()
    assert len(set(generations)) == 3
    with registry.session('a', 'one', ('new-model', ('b', 'a'))) as state:
        assert state.generation != generations[0]
    now[0] = 31.
    with registry.session('a', 'one', ('new-model', ('b', 'a'))):
        pass
    assert len(registry.entries) == 1


def test_registry_cannot_evict_an_inflight_camera_or_overlap_it():
    registry = StreamRegistry(replace(LivePolicy(), max_sessions=1))
    with registry.session('a', 'one', ('model',)):
        with pytest.raises(LiveBusy):
            with registry.session('a', 'one', ('model',)):
                pass
        with pytest.raises(LiveBusy):
            with registry.session('b', 'two', ('model',)):
                pass
    with registry.session('b', 'two', ('model',)):
        assert ('a', 'one') not in registry.entries

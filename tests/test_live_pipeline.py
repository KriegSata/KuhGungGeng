from concurrent.futures import Future
from dataclasses import replace
import threading

from PIL import Image
import pytest

from backend.live_decisions import FrameOrderError, LiveBusy, LivePolicy
from backend.live_pipeline import ByteTrackAssociator, LiveModelAdapter, LivePipeline


def test_real_adapter_serializes_shared_models_and_keeps_low_scores_internal(monkeypatch):
    from types import SimpleNamespace
    lock = threading.Lock()
    calls = []
    def boxes(detector, image, confidence, *, device):
        assert lock.locked()
        assert device == '0'
        calls.append(confidence)
        return [(.8, (10, 20, 60, 70))]
    monkeypatch.setattr('backend.live_pipeline._boxes', boxes)
    classifier = SimpleNamespace(detector=object(), verifier=None, labels=['a', 'b'], lock=lock,
                                 detection_confidence=.35, classify_batch=lambda crops, device: [[.9, .1]])
    adapter = LiveModelAdapter(classifier, detector_device='0')
    image = Image.new('RGB', (100, 100))
    detection = adapter.detect(image, .1, 50)[0]
    assert detection['bounds'] == [.1, .2, .6, .7]
    assert adapter.verify(image, detection).size == (50, 50)
    assert calls == [.1, .6]


class FakeAssociator:
    def __init__(self, policy):
        pass

    def update(self, detections):
        return [(i+1, i) for i in range(len(detections))]


class FakeAdapter:
    def __init__(self):
        self.version = 'fixture-model'
        self.independent = True
        self.detections = [dict(bounds=[.1, .1, .4, .4], detection_confidence=.9)]
        self.vectors = [[.9, .08, .02]]
        self.batches, self.detect_calls = [], []
        self.verified, self.warnings = True, []
        self.fail = False

    def metadata(self):
        return dict(version=self.version, labels=('a', 'b', 'c'), classifier_device='cpu', precision='float32',
                    classifier_input=224, preprocessing='fixture', independent_verifier=self.independent,
                    detection_confidence=.35)

    def detect(self, image, confidence, limit):
        self.detect_calls.append((confidence, limit))
        return self.detections

    def verify(self, image, detection):
        return image if self.verified else None

    def quality(self, crop):
        return self.warnings

    def classify_batch(self, crops):
        self.batches.append(len(crops))
        if self.fail:
            raise RuntimeError('fixture classifier failure')
        return [self.vectors[i % len(self.vectors)] for i in range(len(crops))]


def pipeline(policy=None):
    now = [0.]
    return LivePipeline(policy, lambda: now[0], FakeAssociator), now, FakeAdapter()


def send(p, adapter, sequence, owner='owner', stream='camera', capture=None, gemini_opt_in=False):
    return p.process(owner, stream, sequence, sequence*100 if capture is None else capture,
                     Image.new('RGB', (100, 100)), adapter, {'a': 'Species A', 'b': 'Species B'},
                     decode_ms=1., gemini_opt_in=gemini_opt_in)


class GeminiStub:
    def __init__(self):
        self.futures = []

    def submit(self, crop, labels):
        future = Future()
        self.futures.append(future)
        return future


def test_gemini_opt_in_checks_a_crop_without_blocking_and_tracks_locally():
    p, _, adapter = pipeline()
    p.gemini = GeminiStub()
    adapter.independent = False
    adapter.vectors = [[.63, .27, .10]]
    for seq in range(3):
        assert send(p, adapter, seq, stream='local')['subjects'] == []
    assert not p.gemini.futures
    assert send(p, adapter, 0, gemini_opt_in=True)['subjects'] == []
    checking = send(p, adapter, 1, gemini_opt_in=True)['subjects'][0]
    assert checking['reason'] == 'gemini_checking' and checking['species_id'] is None
    assert len(p.gemini.futures) == 1 and not p.gemini.futures[0].done()
    p.gemini.futures[0].set_result('a')
    adapter.detections[0]['bounds'] = [.12, .1, .42, .4]
    assisted = send(p, adapter, 2, gemini_opt_in=True)['subjects'][0]
    assert assisted['bounds'] == [.12, .1, .42, .4]
    assert assisted['track_id'] == checking['track_id']
    assert assisted['species_id'] == 'a' and assisted['source'] == 'gemini_assisted'
    assert assisted['confidence'] is None
    adapter.detections, saved = [], adapter.detections
    assert send(p, adapter, 3, gemini_opt_in=True)['subjects'] == []
    adapter.detections = saved
    assert send(p, adapter, 4, gemini_opt_in=True)['subjects'] == []
    assert send(p, adapter, 5, gemini_opt_in=True)['subjects'] == []
    assert len(p.gemini.futures) == 1


def test_gemini_disagreement_does_not_override_local_classification():
    p, _, adapter = pipeline()
    p.gemini = GeminiStub()
    adapter.independent = False
    adapter.vectors = [[.63, .27, .10]]
    send(p, adapter, 0, gemini_opt_in=True)
    send(p, adapter, 1, gemini_opt_in=True)
    p.gemini.futures[0].set_result('b')
    assert send(p, adapter, 2, gemini_opt_in=True)['subjects'] == []
    adapter.vectors = [[.93, .05, .02]]
    send(p, adapter, 3, gemini_opt_in=True)
    send(p, adapter, 4, gemini_opt_in=True)
    confirmed = send(p, adapter, 5, gemini_opt_in=True)['subjects'][0]
    assert confirmed['species_id'] == 'a' and 'source' not in confirmed


def test_initial_tracks_classify_immediately_then_schedule_without_repeating_ema():
    p, now, adapter = pipeline()
    outputs = [send(p, adapter, i) for i in range(6)]
    assert adapter.batches == [1, 1, 1, 1]  # frames1,2,3,6; not cached frames4/5
    assert len(adapter.detect_calls) == 6 and all(floor == .1 for floor, _ in adapter.detect_calls)
    assert outputs[0]['subjects'][0]['decision'] == 'checking'
    assert outputs[2]['subjects'][0]['species_id'] == 'a'
    assert outputs[3]['subjects'][0]['fresh_update_count'] == 3
    assert outputs[3]['counts']['classification_skipped'] == 1
    assert not outputs[3]['subjects'][0]['classification_ran']
    assert outputs[5]['subjects'][0]['fresh_update_count'] == 4
    now[0] = 2.1
    assert send(p, adapter, 6)['counts']['classifier_batch'] == 1
    assert set(outputs[0]['timings_ms']) == {'decode', 'detector', 'verification', 'association', 'classification', 'decision', 'server_total'}
    assert outputs[0]['timings_ms']['server_total'] >= 1


def test_all_eligible_crops_use_one_batch_and_track_vectors_stay_separate():
    p, _, adapter = pipeline()
    adapter.detections.append(dict(bounds=[.6, .6, .9, .9], detection_confidence=.8))
    adapter.vectors.append([.02, .96, .02])
    for seq in range(3):
        output = send(p, adapter, seq)
    assert adapter.batches == [2, 2, 2]
    assert [s['species_id'] for s in output['subjects']] == ['a', 'b']


def test_no_unverified_or_poor_quality_box_and_recovered_tracks_need_fresh_evidence():
    p, now, adapter = pipeline()
    for seq in range(3):
        send(p, adapter, seq)
    adapter.verified = False
    assert send(p, adapter, 3)['subjects'] == []
    adapter.verified = True
    assert send(p, adapter, 4)['subjects'][0]['fresh_update_count'] == 1
    adapter.warnings = ['possible_blur_or_low_detail']
    assert send(p, adapter, 5)['subjects'] == []
    adapter.warnings = []
    send(p, adapter, 6)
    remembered = adapter.detections
    adapter.detections = []
    assert send(p, adapter, 7)['subjects'] == []
    adapter.detections = remembered
    recovered = send(p, adapter, 8)
    assert recovered['subjects'][0]['decision'] == 'checking'
    assert recovered['subjects'][0]['fresh_update_count'] == 1
    generation = recovered['stream_generation']
    now[0] = 6
    assert send(p, adapter, 9)['stream_generation'] != generation


def test_uncertain_species_cannot_authorize_boxes_without_independent_verifier():
    p, _, adapter = pipeline()
    adapter.independent = False
    assert send(p, adapter, 0)['subjects'] == []
    send(p, adapter, 1)
    assert send(p, adapter, 2)['subjects'][0]['species_id'] == 'a'
    adapter.vectors = [[.02, .96, .02]]
    send(p, adapter, 3)
    send(p, adapter, 4)
    assert send(p, adapter, 5)['subjects'] == []


def test_duplicates_out_of_order_and_failed_batches_do_not_reuse_evidence():
    p, _, adapter = pipeline()
    first = send(p, adapter, 2)
    for seq, capture in [(2, 200), (1, 100), (3, 199)]:
        with pytest.raises(FrameOrderError):
            send(p, adapter, seq, capture=capture)
    assert adapter.batches == [1]
    adapter.fail = True
    with pytest.raises(RuntimeError):
        send(p, adapter, 3)
    adapter.fail = False
    fresh = send(p, adapter, 4)
    assert fresh['stream_generation'] != first['stream_generation']
    assert fresh['subjects'][0]['fresh_update_count'] == 1


def test_intersecting_tracks_discard_cached_names_and_do_not_classify_ambiguous_crops():
    p, _, adapter = pipeline()
    for seq in range(3):
        send(p, adapter, seq)
    adapter.detections.append(dict(bounds=[.12, .1, .42, .4], detection_confidence=.9))
    assert send(p, adapter, 3)['subjects'] == []
    assert adapter.batches == [1, 1, 1]
    adapter.detections.pop()
    assert send(p, adapter, 4)['subjects'][0]['decision'] == 'checking'


def test_owner_camera_model_and_class_order_do_not_share_evidence():
    p, _, adapter = pipeline()
    for seq in range(3):
        original = send(p, adapter, seq)
    for owner, stream in [('other', 'camera'), ('owner', 'other')]:
        output = send(p, adapter, 0, owner, stream)
        assert output['stream_generation'] != original['stream_generation']
        assert output['subjects'][0]['fresh_update_count'] == 1
    adapter.version = 'replacement'
    fresh = send(p, adapter, 0)
    assert fresh['stream_generation'] != original['stream_generation']
    metadata = adapter.metadata
    adapter.metadata = lambda: dict(metadata(), detector_device='0')
    changed_device = send(p, adapter, 0)
    assert changed_device['stream_generation'] != fresh['stream_generation']
    assert changed_device['subjects'][0]['fresh_update_count'] == 1


def test_overlapping_requests_are_busy_without_blocking_other_streams():
    p, _, adapter = pipeline()
    entered, finish = threading.Event(), threading.Event()
    original = adapter.classify_batch
    def blocking(crops):
        entered.set()
        assert finish.wait(5)
        return original(crops)
    adapter.classify_batch = blocking
    error = []
    def first():
        try:
            send(p, adapter, 0)
        except BaseException as e:
            error.append(e)
    thread = threading.Thread(target=first)
    thread.start()
    try:
        assert entered.wait(5)
        with pytest.raises(LiveBusy):
            send(p, adapter, 1)
        assert send(p, FakeAdapter(), 0, stream='another')['subjects']
    finally:
        finish.set()
        thread.join(5)
    assert not error


def test_tracker_creation_recovery_and_ids_with_real_cpu_bytetrack():
    pytest.importorskip('ultralytics')
    pytest.importorskip('lap')
    a, b = ByteTrackAssociator(LivePolicy()), ByteTrackAssociator(LivePolicy())
    low = dict(bounds=[.1, .1, .4, .4], detection_confidence=.3)
    high = dict(low, detection_confidence=.9)
    assert a.update([low]) == []
    a.update([high])  # late-created tracks require confirmation
    first = a.update([high])[0][0]
    b.update([high])
    assert a.update([low])[0][0] == first
    assert a.update([]) == []
    assert a.update([high])[0][0] == first

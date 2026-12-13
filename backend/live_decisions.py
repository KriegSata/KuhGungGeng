"""Bounded live-session state and full-vector temporal species decisions."""
from contextlib import contextmanager
from concurrent.futures import Future
from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
import threading
import time
import uuid

import numpy as np


class FrameOrderError(ValueError):
    pass


class LiveBusy(RuntimeError):
    pass


@dataclass(frozen=True)
class LivePolicy:
    alpha: float = .25
    confidence: float = .80
    margin: float = .20
    asian_shore_confidence: float = .95
    asian_shore_margin: float = .35
    species_detection_confidence: float = .35
    minimum_updates: int = 3
    buffer_seconds: float = 0.
    classify_interval: int = 3
    recheck_seconds: float = 2.
    evidence_seconds: float = 5.
    retention_seconds: float = 5.
    session_seconds: float = 30.
    max_sessions: int = 128
    max_tracks: int = 64
    max_detections: int = 50
    max_subjects: int = 5
    track_high_thresh: float = .35
    track_low_thresh: float = .1
    new_track_thresh: float = .45
    track_buffer: int = 10
    match_thresh: float = .9

    def __post_init__(self):
        if not math.isfinite(self.buffer_seconds) or not 0 <= self.buffer_seconds <= 30:
            raise ValueError('Invalid classification buffer')
        if not (0 < self.alpha <= 1 and 0 <= self.confidence <= 1 and 0 <= self.margin <= 1):
            raise ValueError('Invalid temporal thresholds')
        if not all(math.isfinite(v) and 0 <= v <= 1 for v in (
                self.asian_shore_confidence, self.asian_shore_margin, self.species_detection_confidence)):
            raise ValueError('Invalid species thresholds')
        if not (0 < self.track_low_thresh < self.track_high_thresh <= self.new_track_thresh <= 1):
            raise ValueError('Require low < high <= new track thresholds')
        if not 0 < self.match_thresh <= 1:
            raise ValueError('Invalid tracking match threshold')
        if any(not math.isfinite(v) or v <= 0 for v in (
            self.recheck_seconds, self.evidence_seconds, self.retention_seconds, self.session_seconds)):
            raise ValueError('Invalid temporal expiration')
        if any(type(v) is not int or v < 1 for v in (
            self.minimum_updates, self.classify_interval, self.max_sessions, self.max_tracks,
            self.max_detections, self.max_subjects, self.track_buffer)):
            raise ValueError('Invalid temporal bounds')
        if self.max_subjects > self.max_tracks:
            raise ValueError('Subjects cannot exceed track capacity')

    @property
    def version(self):
        text = json.dumps(asdict(self), sort_keys=True)
        return 'live-temporal-v1-' + hashlib.sha256(text.encode()).hexdigest()[:12]

    def thresholds(self, label):
        # Provisional false-positive guard, not calibrated probabilities.
        if label == 'hemigrapsus-sanguineus':
            return max(self.confidence, self.asian_shore_confidence), max(self.margin, self.asian_shore_margin)
        return self.confidence, self.margin


@dataclass
class Evidence:
    labels: tuple[str, ...]
    policy: LivePolicy
    ema: np.ndarray | None = None
    updates: int = 0
    stable_updates: int = 0
    stable_since: float | None = None
    last_update: float | None = None
    last_frame: int = -1
    winner: int | None = None
    reason: str = 'collecting_evidence'

    def clear(self, reason='collecting_evidence'):
        self.ema = None
        self.updates = self.stable_updates = 0
        self.stable_since = None
        self.last_update = None
        self.last_frame = -1
        self.winner = None
        self.reason = reason

    def decision(self, now):
        if self.ema is None or self.last_update is None:
            return dict(decision='unsure' if self.reason in {'conflicting_crops', 'weak_detection'} else 'checking',
                        species_id=None, reason=self.reason, confidence=None, margin=None,
                        fresh_update_count=0, evidence_age_ms=None,
                        buffer_duration_ms=self.policy.buffer_seconds*1000, buffer_remaining_ms=None)
        order = np.argsort(self.ema)[::-1]
        top, second = int(order[0]), int(order[1])
        confidence, margin = float(self.ema[top]), float(self.ema[top]-self.ema[second])
        required_confidence, required_margin = self.policy.thresholds(self.labels[top])
        age = max(0., now-self.last_update)
        if age >= self.policy.evidence_seconds:
            decision, reason = 'unsure', 'stale_evidence'
        elif self.reason in {'low_confidence', 'low_margin', 'contradictory_evidence'}:
            decision, reason = 'unsure', self.reason
        elif self.stable_updates < self.policy.minimum_updates:
            decision, reason = 'checking', 'collecting_evidence'
        elif confidence < required_confidence or margin < required_margin:
            decision, reason = 'unsure', 'weak_aggregate'
        elif self.stable_since is None or self.last_update-self.stable_since < self.policy.buffer_seconds:
            decision, reason = 'checking', 'buffering'
        else:
            decision, reason = 'identified', 'temporal_confidence'
        return dict(decision=decision, species_id=self.labels[top] if decision == 'identified' else None,
                    reason=reason, confidence=confidence, margin=margin, fresh_update_count=self.updates,
                    evidence_age_ms=age*1000, buffer_duration_ms=self.policy.buffer_seconds*1000,
                    buffer_remaining_ms=(max(0., self.policy.buffer_seconds-(self.last_update-self.stable_since))*1000
                                         if decision == 'checking' and self.stable_since is not None else None))

    def due(self, frame, now):
        return (self.decision(now)['decision'] != 'identified' or self.last_update is None
                or frame-self.last_frame >= self.policy.classify_interval
                or now-self.last_update >= self.policy.recheck_seconds)

    def validate_vector(self, values):
        vector = np.asarray(values, dtype=np.float64)
        if (vector.shape != (len(self.labels),) or len(self.labels) < 2 or not np.isfinite(vector).all()
                or np.any(vector < 0) or np.any(vector > 1) or abs(float(vector.sum())-1) > 1e-4):
            raise ValueError('Expected a full finite ordered probability vector')
        return vector/vector.sum()

    def observe_views(self, views, frame, now):
        if not views:
            raise ValueError('Expected at least one crop view')
        vectors = [self.validate_vector(values) for values in views]
        if frame <= self.last_frame:
            raise FrameOrderError('Classification update already counted')
        if len({int(np.argmax(vector)) for vector in vectors}) != 1:
            self.clear('conflicting_crops')
            return
        # Two views of one frame count once. Either view can veto a name.
        winner = int(np.argmax(vectors[0]))
        confidence, margin = self.policy.thresholds(self.labels[winner])

        def headroom(vector):
            ordered = np.sort(vector)
            return min(float(ordered[-1])-confidence, float(ordered[-1]-ordered[-2])-margin)

        self.observe(min(vectors, key=headroom), frame, now)

    def observe(self, values, frame, now):
        vector = self.validate_vector(values)
        if frame <= self.last_frame:
            raise FrameOrderError('Classification update already counted')
        order = np.argsort(vector)[::-1]
        winner = int(order[0])
        required_confidence, required_margin = self.policy.thresholds(self.labels[winner])
        contradiction = self.winner is not None and winner != self.winner
        if self.last_update is not None and (now-self.last_update >= self.policy.evidence_seconds or contradiction):
            self.clear('contradictory_evidence' if contradiction else 'collecting_evidence')
        self.ema = vector.copy() if self.ema is None else self.policy.alpha*vector+(1-self.policy.alpha)*self.ema
        self.updates += 1
        self.last_frame, self.last_update = frame, now
        if vector[winner] < required_confidence:
            self.reason, self.stable_updates = 'low_confidence', 0
            self.stable_since = None
        elif vector[winner]-vector[int(order[1])] < required_margin:
            self.reason, self.stable_updates = 'low_margin', 0
            self.stable_since = None
        else:
            if self.stable_since is None:
                self.stable_since = now
            self.stable_updates += 1
            self.reason = 'contradictory_evidence' if contradiction else 'collecting_evidence'
        self.winner = winner


@dataclass
class TrackMemory:
    evidence: Evidence
    seen: float
    frame: int
    verified_at: float | None = None
    verified_bounds: list[float] | None = None
    gemini_check: Future[str | None] | None = None
    gemini_until: float = 0.
    gemini_winner: int | None = None

    def clear(self, reason):
        self.evidence.clear(reason)
        self.verified_at = None
        self.verified_bounds = None
        self.gemini_until = 0.


@dataclass
class Stream:
    token: tuple
    generation: str = field(default_factory=lambda: str(uuid.uuid4()))
    sequence: int = -1
    capture_ms: float = -1.
    frame: int = 0
    touched: float = 0.
    processing: bool = False
    last_frame_time: float | None = None
    associator: object | None = None
    tracks: dict = field(default_factory=dict)

    def reset_tracking(self):
        self.generation = str(uuid.uuid4())
        self.associator = None
        self.tracks.clear()


class StreamRegistry:
    def __init__(self, policy, clock=time.monotonic):
        self.policy, self.clock = policy, clock
        self.entries, self.lock = {}, threading.Lock()

    @contextmanager
    def session(self, owner, stream, token):
        with self.lock:
            now = self.clock()
            for key, value in list(self.entries.items()):
                if not value.processing and now-value.touched >= self.policy.session_seconds:
                    del self.entries[key]
            key = (owner, stream)
            state = self.entries.get(key)
            if state is not None and state.processing:
                raise LiveBusy('This camera has a frame in progress')
            if state is None or state.token != token:
                if state is None and len(self.entries) >= self.policy.max_sessions:
                    idle = [(k, v) for k, v in self.entries.items() if not v.processing]
                    if not idle:
                        raise LiveBusy('Live sessions are busy')
                    del self.entries[min(idle, key=lambda item: item[1].touched)[0]]
                state = Stream(token=token, touched=now)
                self.entries[key] = state
            state.processing = True
        try:
            yield state
        finally:
            with self.lock:
                state.touched, state.processing = self.clock(), False

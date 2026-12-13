"""Opt-in live v2: detect/associate each frame, classify scheduled verified crops."""
import math
import os
import time
from types import SimpleNamespace

import numpy as np
from PIL import ImageOps

from .crab_guard import VERIFICATION_CONFIDENCE, _boxes
from .images import photo_warnings
from .live_decisions import Evidence, FrameOrderError, LivePolicy, StreamRegistry, TrackMemory


SCHEMA_VERSION = 'shellfie.live.v2'
BAD_QUALITY = {'underexposed', 'overexposed', 'possible_blur_or_low_detail'}


class LiveModelAdapter:
    def __init__(self, classifier, device='cpu', detector_device='cpu'):
        if classifier.detector is None or not callable(getattr(classifier, 'classify_batch', None)):
            raise ValueError('Live v2 requires a detector and batch-capable species classifier')
        self.classifier, self.device = classifier, device
        self.detector_device = detector_device
        self.labels = tuple(classifier.labels)
        self.independent_verifier = classifier.verifier is not None

    def metadata(self):
        return dict(version=self.classifier.info()['version'], labels=self.labels,
                    classifier_device=self.device, detector_device=self.detector_device,
                    precision='float32', classifier_input=224,
                    preprocessing='exif-rgb/native-and-whole-crop-consensus/ultralytics-classify-224',
                    independent_verifier=self.independent_verifier,
                    detection_confidence=self.classifier.detection_confidence)

    def detect(self, image, confidence, limit):
        with self.classifier.lock:
            return [dict(bounds=[l/image.width, t/image.height, r/image.width, b/image.height],
                         pixel_bounds=(l, t, r, b), detection_confidence=score)
                    for score, (l, t, r, b) in _boxes(self.classifier.detector, image, confidence,
                                                   device=self.detector_device, live=True,
                                                   imgsz=960 if max(image.size) > 960 else 640)[:limit]]

    def verify(self, image, detection):
        crop = image.crop(detection['pixel_bounds'])
        with self.classifier.lock:
            if not _boxes(self.classifier.detector, crop, VERIFICATION_CONFIDENCE, device=self.detector_device, live=True):
                return None
            if self.classifier.verifier is not None and not self.classifier.verifier(crop):
                return None
        return crop

    def quality(self, crop):
        return photo_warnings(crop)

    def classify_batch(self, crops):
        # Native center cropping can remove shell edges and legs on wide crabs.
        inputs, groups = [], []
        for crop in crops:
            indices = [len(inputs)]
            inputs.append(crop)
            if max(crop.size) / min(crop.size) > 1.1:
                indices.append(len(inputs))
                edge = max(crop.size)
                inputs.append(ImageOps.pad(crop, (edge, edge), color=(114, 114, 114)))
            groups.append(indices)
        vectors = self.classifier.classify_batch(inputs, device=self.device)
        if len(vectors) != len(inputs):
            raise ValueError('Classifier view batch size changed')
        return [[vectors[index] for index in group] for group in groups]


class ByteTrackAssociator:
    def __init__(self, policy):
        os.environ['YOLO_AUTOINSTALL'] = 'false'
        from ultralytics.trackers.byte_tracker import BYTETracker
        self.tracker = BYTETracker(SimpleNamespace(track_high_thresh=policy.track_high_thresh,
            track_low_thresh=policy.track_low_thresh, new_track_thresh=policy.new_track_thresh,
            track_buffer=policy.track_buffer, match_thresh=policy.match_thresh, fuse_score=False))

    def update(self, detections):
        from ultralytics.engine.results import Boxes
        rows = [[*(np.asarray(d['bounds'])*1000), d['detection_confidence'], 0] for d in detections]
        boxes = Boxes(np.asarray(rows, dtype=np.float32).reshape(-1, 6), (1000, 1000))
        return [(int(t[4]), int(t[-1])) for t in self.tracker.update(boxes)]


def overlap(a, b):
    shared = max(0., min(a[2], b[2])-max(a[0], b[0]))*max(0., min(a[3], b[3])-max(a[1], b[1]))
    union = (a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-shared
    return shared/union if union > 0 else 0.


class LivePipeline:
    def __init__(self, policy=None, clock=time.monotonic, associator_factory=ByteTrackAssociator, gemini=None):
        self.policy, self.clock = policy or LivePolicy(), clock
        self.registry = StreamRegistry(self.policy, clock)
        self.associator_factory = associator_factory
        self.gemini = gemini

    def process(self, owner, stream, sequence, capture_ms, image, adapter, names, decode_ms=0., gemini_opt_in=False):
        if (type(sequence) is not int or not 0 <= sequence <= 2**53-1
                or not math.isfinite(capture_ms) or capture_ms < 0):
            raise ValueError('Invalid frame sequence/capture timestamp')
        metadata = adapter.metadata()
        labels = tuple(metadata['labels'])
        if (len(labels) < 2 or len(labels) != len(set(labels))
                or any(not isinstance(label, str) or not label for label in labels) or not metadata['version']):
            raise ValueError('Invalid model identity/class order')
        token = (metadata['version'], labels, self.policy.version, metadata['classifier_device'], metadata.get('detector_device', 'cpu'),
                 metadata['independent_verifier'], metadata['detection_confidence'], metadata['preprocessing'],
                 gemini_opt_in)
        with self.registry.session(owner, stream, token) as state:
            if sequence <= state.sequence or capture_ms < state.capture_ms:
                raise FrameOrderError('Duplicate or out-of-order camera frame')
            state.sequence, state.capture_ms = sequence, capture_ms
            try:
                return self._process(state, image, adapter, names, metadata, decode_ms, gemini_opt_in)
            except Exception:
                # Failed partial work must not leave labels reusable next time.
                state.reset_tracking()
                raise

    def _process(self, state, image, adapter, names, metadata, decode_ms, gemini_opt_in):
        start = now = self.clock()
        if state.last_frame_time is not None and now-state.last_frame_time >= self.policy.retention_seconds:
            state.reset_tracking()
        state.last_frame_time, state.frame = now, state.frame+1
        timings = dict(decode=decode_ms, detector=0., verification=0., association=0., classification=0., decision=0.)
        stage = self.clock()
        detections = adapter.detect(image, self.policy.track_low_thresh, self.policy.max_detections)[:self.policy.max_detections]
        for detection in detections:
            bounds, score = detection['bounds'], detection['detection_confidence']
            if (len(bounds) != 4 or not all(math.isfinite(v) for v in (*bounds, score))
                    or not 0 <= bounds[0] < bounds[2] <= 1 or not 0 <= bounds[1] < bounds[3] <= 1 or not 0 <= score <= 1):
                raise ValueError('Invalid detection')
        timings['detector'] = (self.clock()-stage)*1000
        stage = self.clock()
        if state.associator is None:
            state.associator = self.associator_factory(self.policy)
        associations = state.associator.update(detections)[:self.policy.max_tracks]
        if len({t for t, _ in associations}) != len(associations) or len({i for _, i in associations}) != len(associations):
            raise ValueError('Ambiguous tracker output')
        timings['association'] = (self.clock()-stage)*1000
        active = []
        for track_id, index in associations:
            if type(track_id) is not int or track_id < 1 or type(index) is not int or not 0 <= index < len(detections):
                raise ValueError('Invalid tracker association')
            memory = state.tracks.get(track_id)
            if memory is None or now-memory.seen >= self.policy.retention_seconds:
                memory = TrackMemory(Evidence(tuple(metadata['labels']), self.policy), now, state.frame)
                state.tracks[track_id] = memory
            elif memory.frame != state.frame-1:
                memory.clear('recovered_track_requires_fresh_evidence')
            memory.seen, memory.frame = now, state.frame
            active.append((track_id, memory, detections[index]))
        state.tracks = {k: v for k, v in state.tracks.items() if now-v.seen < self.policy.retention_seconds}
        while len(state.tracks) > self.policy.max_tracks:
            del state.tracks[min(state.tracks, key=lambda k: state.tracks[k].seen)]
        stage = self.clock()
        eligible, poor_quality = [], False
        for track_id, memory, detection in active[:self.policy.max_subjects]:
            if any(other_id != track_id and overlap(detection['bounds'], other['bounds']) >= .25
                   for other_id, _, other in active):
                memory.clear('ambiguous_association')
                continue
            # Reuse a recent crop check only between species updates on a strong, unmoved track.
            reuse = (not memory.evidence.due(state.frame, now)
                     and detection['detection_confidence'] >= self.policy.species_detection_confidence
                     and memory.verified_at is not None and now-memory.verified_at < .75
                     and memory.verified_bounds is not None
                     and overlap(detection['bounds'], memory.verified_bounds) >= .7)
            crop = (image.crop(tuple(round(v * (image.width if i % 2 == 0 else image.height))
                                     for i, v in enumerate(detection['bounds'])))
                    if reuse else adapter.verify(image, detection))
            if crop is None:
                memory.clear('verification_failed')
                continue
            if not reuse:
                memory.verified_at, memory.verified_bounds = now, list(detection['bounds'])
            if BAD_QUALITY.intersection(adapter.quality(crop)):
                poor_quality = True
                memory.clear('poor_image_quality')
                continue
            if detection['detection_confidence'] < self.policy.species_detection_confidence:
                memory.clear('weak_detection')
                if detection['detection_confidence'] < self.policy.new_track_thresh:
                    continue
            eligible.append((track_id, memory, detection, crop))
        timings['verification'] = (self.clock()-stage)*1000
        stage = self.clock()
        due = [item for item in eligible
               if item[2]['detection_confidence'] >= self.policy.species_detection_confidence
               and item[1].evidence.due(state.frame, now)]
        if due:
            vectors = adapter.classify_batch([item[3] for item in due])
            if len(vectors) != len(due):
                raise ValueError('Classifier batch size changed')
            observed_at = self.clock()
            for (_, memory, _, _), views in zip(due, vectors, strict=True):
                evidence = memory.evidence
                previous_update = evidence.last_update
                evidence.observe_views(views, state.frame, observed_at)
                if memory.gemini_check is not None and (evidence.winner != memory.gemini_winner
                        or previous_update is None or observed_at-previous_update >= self.policy.evidence_seconds):
                    memory.gemini_until = 0.
        timings['classification'] = (self.clock()-stage)*1000
        stage = self.clock()
        due_ids = {item[0] for item in due}
        subjects = []
        for track_id, memory, detection, crop in eligible:
            now = self.clock()
            decision = memory.evidence.decision(now)
            if self.gemini is not None and gemini_opt_in and decision['decision'] != 'identified':
                decision = self._assist(memory, decision, crop, now)
            identity = decision['species_id']
            subjects.append(dict(**decision, track_id=track_id, bounds=detection['bounds'],
                                 tentative=not metadata['independent_verifier'] and identity is None,
                                 name=names.get(identity) if identity else None,
                                 classification_ran=track_id in due_ids, detection_confidence=detection['detection_confidence']))
        timings['decision'] = (self.clock()-stage)*1000
        processed_at = self.clock()*1000
        timings['server_total'] = (self.clock()-start)*1000+decode_ms
        return dict(schema_version=SCHEMA_VERSION, sequence=state.sequence, capture_ms=state.capture_ms,
                    stream_generation=state.generation, model_version=metadata['version'], policy_version=self.policy.version,
                    processed_monotonic_ms=processed_at, subjects=subjects,
                    reason=None if subjects else 'species_checking' if eligible else 'poor_image_quality' if poor_quality else 'no_crab_detected',
                    timings_ms=timings, counts=dict(detections=len(detections), tracked=len(active), verified=len(eligible),
                                                   classifier_batch=len(due), classification_skipped=len(eligible)-len(due)),
                    runtime={**{k: metadata[k] for k in ('classifier_device', 'precision', 'classifier_input', 'preprocessing')},
                             'detector_device': metadata.get('detector_device', 'cpu'),
                             'probability_calibrated': False, 'ood_evaluated': False})

    def _assist(self, memory, decision, crop, now):
        evidence = memory.evidence
        # Require a plausible local species before asking for a second opinion.
        if (self.policy.buffer_seconds > 0
                or decision['reason'] not in {'collecting_evidence', 'low_confidence', 'low_margin', 'weak_aggregate'}
                or evidence.winner is None or evidence.updates < 2 or decision['confidence'] < .35):
            return decision
        species_id = evidence.labels[evidence.winner]
        # Keep the stricter local gate for Asian shore crab when Gemini is enabled.
        if species_id == 'hemigrapsus-sanguineus':
            return decision
        if memory.gemini_check is None:
            memory.gemini_check = self.gemini.submit(crop, evidence.labels)
            memory.gemini_winner = evidence.winner
            memory.gemini_until = now + 6
        if memory.gemini_check is None or now >= memory.gemini_until:
            return decision
        if not memory.gemini_check.done():
            return dict(decision, decision='checking', reason='gemini_checking')
        # A cloud result can corroborate the current local winner. Normal local
        # confirmations take precedence, and an ambiguous track drops the result.
        try:
            species = memory.gemini_check.result()
        except Exception:
            memory.gemini_until = 0.
            return decision
        if species != species_id:
            return decision
        return dict(decision, decision='identified', species_id=species, source='gemini_assisted',
                    reason='gemini_corroborated', confidence=None, margin=None)

"""Local experimental YOLO classifier using its native preprocessing."""
import hashlib
from pathlib import Path
import threading

from PIL import Image

from .crab_guard import detect_crop

from ultralytics import YOLO


class ExperimentalClassifier:
    def __init__(self, checkpoint: str, species_ids: set[str], *, detector_checkpoint: str = "",
                 detection_confidence: float = 0.35, detector=None):
        path = Path(checkpoint).resolve()
        if not path.is_file():
            raise FileNotFoundError(f'Trained checkpoint is missing: {path}. Pull the latest repository including best.pt; no retraining is required.')
        self.model = YOLO(str(path), task='classify')
        if self.model.task != 'classify':
            raise ValueError('Experimental checkpoint must be a classifier')
        self.labels = [self.model.names[i] for i in range(len(self.model.names))]
        if len(set(self.labels)) != len(self.labels) or not set(self.labels) <= species_ids:
            raise ValueError('Classifier labels must be unique, registered species IDs')
        self.version = 'experimental-yolov8-cls-' + hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        self.detector = detector
        self.detection_confidence = detection_confidence
        if detector_checkpoint:
            detector_path = Path(detector_checkpoint).resolve()
            if not detector_path.is_file():
                raise FileNotFoundError(f"Trained crab detector checkpoint is missing: {detector_path}")
            self.detector = YOLO(str(detector_path))
            if self.detector.task not in {"detect", "segment"} or self.detector.names != {0: "crab"}:
                raise ValueError("The experimental crab detector must have one detection class named crab")
            digest = hashlib.sha256(detector_path.read_bytes()).hexdigest()[:12]
            self.version += f"-det-{digest}-conf-{detection_confidence}"
        elif detector is not None:
            self.version += f"-yoloe-26m-conf-{detection_confidence}"
        self.lock = threading.Lock()

    def info(self):
        return dict(available=True, version=self.version, species_ids=self.labels,
                    dataset_version='crabs-folder-split-seed42', experimental=True,
                    approved_for_release=False)

    def predict(self, image: Path | Image.Image, quality: list[str], top_k: int):
        # Ultralytics owns resize/center-crop, RGB conversion, scaling, and softmax.
        # Its predictor retains mutable state, so serialize access across requests.
        with self.lock:
            source = image if isinstance(image, Image.Image) else str(image)
            if self.detector is not None:
                source = detect_crop(self.detector, image, self.detection_confidence)
                if source is None:
                    return dict(status="insufficient_information", reason="no_crab_detected",
                                candidates=[], experimental=True,
                                ood=dict(detected=None, score=None, method="not_evaluated"),
                                confidence_explanation="The detector found no crab above its detection threshold.")
            result = self.model.predict(source=source, imgsz=224, device='cpu', verbose=False)[0]
            scores = result.probs.data.cpu().numpy()
        order = scores.argsort()[::-1]
        bad_quality = any(q in quality for q in ['underexposed', 'overexposed', 'possible_blur_or_low_detail'])
        uncertain = scores[order[0]] < .7 or scores[order[0]] - scores[order[1]] < .15
        reason = 'poor_image_quality' if bad_quality else 'ambiguous_species' if uncertain else None
        return dict(status='insufficient_information' if reason else 'identified', reason=reason,
                    candidates=[dict(species_id=self.labels[i], confidence=round(float(scores[i]), 5)) for i in order[:top_k]],
                    ood=dict(detected=None, score=None, method='not_evaluated'),
                    experimental=True,
                    confidence_explanation='Experimental classifier: scores compare the eight trained species and are not calibrated probabilities. Unknown species may still receive high scores. These results do not establish food safety.')

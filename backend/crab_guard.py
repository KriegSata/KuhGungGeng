"""Crab presence validation using the bundled local YOLOE model."""

from math import ceil, floor, isfinite
import os
from threading import Lock

from PIL import Image

from ml.annotate_crabs import CONFIG, load_proposer
from .images import photo_warnings


# Ultralytics reads these settings on import.
os.environ["YOLO_OFFLINE"] = "true"
os.environ["YOLO_AUTOINSTALL"] = "false"


class CrabValidationUnavailable(RuntimeError):
    """The local detector could not produce a verdict."""


class LocalCrabDetector:
    def __init__(self, config, config_path=CONFIG):
        import torch

        self.model = load_proposer(config_path)
        self.device = config["device"] if torch.cuda.is_available() else "cpu"
        self.size = config["proposal_image_size"]
        self.retry_size = config["proposal_retry_image_size"]
        self.iou = config["proposal_iou"]
        self.lock = Lock()

    def predict(self, *, source, imgsz, device, conf, verbose):
        options = dict(source=source, device=self.device, conf=conf, iou=self.iou,
                       agnostic_nms=True, verbose=verbose)
        with self.lock:
            results = self.model.predict(imgsz=self.size, **options)
            boxes = results[0].boxes
            if self.retry_size != self.size and (boxes is None or not len(boxes)):
                results = self.model.predict(imgsz=self.retry_size, **options)
        return results

    def predict_live(self, *, source, imgsz, device, conf, verbose):
        # The browser already requests a larger frame after missed detections.
        # Do one detector forward per live call instead of repeating 640+960
        # inference for every empty frame and every rejected crop.
        with self.lock:
            return self.model.predict(source=source, imgsz=imgsz, device=device, conf=conf,
                                      iou=self.iou, agnostic_nms=True, verbose=verbose)


POLICY_VERSION = 3
MIN_VERIFICATION_CONFIDENCE = 0.60
MAX_SUBJECTS = 5


def _boxes(detector, image, confidence, *, device='cpu', live=False, imgsz=640):
    try:
        predict = getattr(detector, 'predict_live', detector.predict) if live else detector.predict
        result = predict(source=image, imgsz=imgsz, device=device, conf=confidence, verbose=False)[0]
        boxes = result.boxes
        if boxes is None or not len(boxes):
            return []
        proposals = []
        for coordinates, score in zip(boxes.xyxy.tolist(), boxes.conf.tolist(), strict=True):
            if not all(map(isfinite, (*coordinates, score))):
                raise ValueError("Nonfinite detection")
            left, top, right, bottom = coordinates
            bounds = (max(0, floor(left)), max(0, floor(top)),
                      min(image.width, ceil(right)), min(image.height, ceil(bottom)))
            if score >= confidence and bounds[0] < bounds[2] and bounds[1] < bounds[3]:
                proposals.append((score, bounds))
        return sorted(proposals, reverse=True)
    except (OSError, RuntimeError, ValueError, IndexError) as error:
        raise CrabValidationUnavailable("Local crab detection failed") from error


def verified_crops(detector, image, confidence, *, with_scores=False):
    """Require a second detection on each proposed crop before classification."""
    if not isinstance(image, Image.Image):
        try:
            with Image.open(image) as source:
                image = source.convert("RGB")
        except OSError as error:
            raise CrabValidationUnavailable("Could not read the photo for detection") from error
    threshold = max(confidence, MIN_VERIFICATION_CONFIDENCE)
    for score, (left, top, right, bottom) in _boxes(detector, image, confidence)[:MAX_SUBJECTS]:
        crop = image.crop((left, top, right, bottom))
        if _boxes(detector, crop, threshold):
            item = ([left / image.width, top / image.height,
                     right / image.width, bottom / image.height], crop)
            yield (*item, score) if with_scores else item


def predict_subjects(detector, image, confidence, quality, top_k, classify, verifier=None):
    subjects = []
    crops = list(verified_crops(detector, image, confidence, with_scores=True))
    for bounds, crop, detection_confidence in crops:
        if verifier is not None and not verifier(crop):
            continue
        warnings = photo_warnings(crop)
        result = classify(crop, warnings, top_k)
        if result["status"] != "identified":
            result["candidates"] = []
            if result["reason"] == "no_crab_detected":
                result["reason"] = "ambiguous_species"
        subjects.append({**result, "bounds": bounds, "detection_confidence": detection_confidence, "quality_warnings": warnings})
    if not subjects:
        return {"status": "insufficient_information", "reason": "no_crab_detected",
                "candidates": [], "ood": {"detected": None, "score": None, "method": "not_evaluated"}}
    primary = next((subject for subject in subjects if subject["status"] == "identified"), subjects[0])
    return {**{key: value for key, value in primary.items() if key != "bounds"}, "subjects": subjects}

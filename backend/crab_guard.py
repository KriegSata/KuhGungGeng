"""Crab presence validation using the bundled local YOLOE model."""

from math import ceil, floor
import os
from threading import Lock

from PIL import Image

from ml.annotate_crabs import CONFIG, load_proposer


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


def detect_crop(detector, image, confidence):
    """Return the highest-confidence crab crop, or None when no box passes."""
    try:
        if not isinstance(image, Image.Image):
            with Image.open(image) as source:
                image = source.convert("RGB")
        result = detector.predict(source=image, imgsz=640, device="cpu",
                                  conf=confidence, verbose=False)[0]
    except (OSError, RuntimeError, ValueError) as error:
        raise CrabValidationUnavailable("Local crab detection failed") from error
    boxes = result.boxes
    if boxes is None or not len(boxes):
        return None
    left, top, right, bottom = boxes.xyxy[int(boxes.conf.argmax().item())].tolist()
    crop = (max(0, floor(left)), max(0, floor(top)),
            min(image.width, ceil(right)), min(image.height, ceil(bottom)))
    if crop[0] >= crop[2] or crop[1] >= crop[3]:
        return None
    return image.crop(crop)

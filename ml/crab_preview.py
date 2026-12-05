"""Run the local YOLOE and species-classifier prototype without a photo dataset."""

from contextlib import asynccontextmanager
import json
import os
from pathlib import Path

from PIL import Image

from .annotate_crabs import CONFIG, load_proposer

DATA = CONFIG.parent.parent / "data" / "crab-preview"


class ProposalDetector:
    def __init__(self, config):
        import torch

        self.model = load_proposer(CONFIG)
        self.device = config["device"] if torch.cuda.is_available() else "cpu"
        self.size = config["proposal_image_size"]
        self.retry_size = config["proposal_retry_image_size"]
        self.iou = config["proposal_iou"]

    def predict(self, *, source, imgsz, device, conf, verbose):
        options = dict(source=source, device=self.device, conf=conf, iou=self.iou,
                       agnostic_nms=True, verbose=verbose)
        results = self.model.predict(imgsz=self.size, **options)
        boxes = results[0].boxes
        if self.retry_size != self.size and (boxes is None or not len(boxes)):
            results = self.model.predict(imgsz=self.retry_size, **options)
        return results


class LocalProposalGuard:
    """Use the local detector as a crab-presence check in the preview app."""

    def __init__(self, inference):
        self.inference = inference

    def info(self):
        return {"configured": True, "required": True, "policy": "experimental_local_crab_presence"}

    def check(self, image):
        try:
            with Image.open(image) as source, self.inference.lock:
                crop = self.inference._detect_crop(source.convert("RGB"))
        except (OSError, RuntimeError):
            return "crab_validation_unavailable"
        return "no_crab_detected" if crop is None else None


def create_preview_app(data_dir=DATA):
    from backend.config import Settings
    from backend.main import create_app

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    data_dir = Path(data_dir).resolve()
    os.environ.setdefault("YOLO_CONFIG_DIR", str(data_dir / "ultralytics"))
    app = create_app(Settings(
        _env_file=None,
        app_env="development",
        data_dir=data_dir,
        database_url=f"sqlite:///{(data_dir / 'preview.db').as_posix()}",
        allowed_origins="http://localhost:3000,http://127.0.0.1:3000",
        experimental_classifier=str((CONFIG.parent / config["classifier_path"]).resolve()),
        experimental_crab_detector="",
        model_manifest="",
        clamav_host="",
    ))
    base_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        async with base_lifespan(app):
            inference = app.state.inference
            inference.detector = ProposalDetector(config)
            inference.detection_confidence = config["proposal_confidence"]
            inference.version += f"-yoloe-26m-visual-prototype-conf-{inference.detection_confidence}"
            app.state.crab_guard = LocalProposalGuard(inference)
            yield

    app.router.lifespan_context = lifespan
    return app

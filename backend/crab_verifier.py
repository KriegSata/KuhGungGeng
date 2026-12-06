"""A separately trained binary classifier for detector crops."""
from hashlib import sha256
from math import isfinite
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .crab_guard import CrabValidationUnavailable


def verifier_input(image):
    import torch

    square = ImageOps.pad(image.convert("RGB"), (160, 160), color=(127, 127, 127))
    return torch.from_numpy(np.asarray(square, dtype=np.float32)).permute(2, 0, 1) / 255


class CrabVerifier:
    def __init__(self, checkpoint, threshold):
        import torch

        path = Path(checkpoint)
        self.version = sha256(path.read_bytes()).hexdigest()[:12]
        self.model = torch.jit.load(str(path), map_location="cpu").eval()
        self.threshold = threshold

    def __call__(self, crop):
        import torch

        try:
            with torch.inference_mode():
                score = self.model(verifier_input(crop).unsqueeze(0)).sigmoid().item()
            if not isfinite(score):
                raise ValueError("Nonfinite crab verifier score")
        except (RuntimeError, ValueError) as error:
            raise CrabValidationUnavailable("Local crab verifier failed") from error
        return score >= self.threshold

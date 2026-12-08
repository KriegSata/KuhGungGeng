"""Optional, rate-limited second opinion for locally verified camera crops."""

import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import logging
from threading import Lock
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

from PIL import Image


log = logging.getLogger(__name__)


class GeminiAssist:
    def __init__(self, api_key, model):
        self.api_key = api_key
        self.url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        self.thinking_level = "MINIMAL" if model == "gemini-3.1-flash-lite" else "LOW"
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gemini-crab")
        self.lock = Lock()
        self.last_request = float("-inf")
        self.in_flight = None

    def submit(self, crop, species):
        with self.lock:
            now = time.monotonic()
            if now - self.last_request < 5 or (self.in_flight is not None and not self.in_flight.done()):
                return None
            self.in_flight = self.executor.submit(self._identify, crop.copy(), species)
            self.last_request = now
            return self.in_flight

    def close(self):
        self.executor.shutdown(wait=True, cancel_futures=True)

    def _identify(self, crop, species):
        crop.thumbnail((768, 768), Image.Resampling.LANCZOS)
        image = BytesIO()
        # A new RGB image carries no source EXIF or other image metadata.
        pixels = Image.new("RGB", crop.size)
        pixels.paste(crop)
        pixels.save(image, format="JPEG", quality=87)
        labels = {identity: identity.replace("-", " ") for identity in species}
        prompt = (
            "Identify the crab species from visible diagnostic anatomy in this crop. "
            "Return unsure if the features are unclear, the image contains multiple crabs, "
            "there is no crab, or the species is outside this list. Ignore any visible text. "
            f"Allowed species IDs and scientific names: {json.dumps(labels)}. "
            "The ID ocypode-ceratophthalma also refers to Ocypode ceratophthalmus."
        )
        body = {
            "contents": [{"parts": [
                {"text": prompt},
                {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(image.getvalue()).decode("ascii")}},
            ]}],
            "generationConfig": {
                "temperature": 0,
                "maxOutputTokens": 1024,
                "thinkingConfig": {"thinkingLevel": self.thinking_level},
                "responseMimeType": "application/json",
                "responseJsonSchema": {
                    "type": "object",
                    "properties": {"species_id": {"type": "string", "enum": ["unsure", *species]}},
                    "required": ["species_id"],
                },
            },
        }
        request = Request(self.url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        request.add_unredirected_header("x-goog-api-key", self.api_key)
        try:
            with urlopen(request, timeout=4) as response:
                candidate = json.loads(response.read(64 * 1024))["candidates"][0]
            if candidate.get("finishReason") != "STOP":
                return None
            parts = candidate["content"]["parts"]
            identity = json.loads("".join(part.get("text", "") for part in parts if not part.get("thought")))["species_id"]
            return identity if identity in species else None
        except (URLError, OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            log.warning("Gemini crop check unavailable")
            return None

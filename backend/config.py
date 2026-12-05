from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_env: str = "development"
    database_url: str = "sqlite:///./data/crab.db"
    data_dir: Path = Path("data")
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    admin_api_key: str = ""
    model_manifest: str = ""
    experimental_classifier: str = ""
    experimental_crab_detector: str = ""
    crab_detection_confidence: float = Field(default=0.35, gt=0, le=1)
    use_bundled_classifier: bool = True
    crab_guard_base_url: str = "https://api.openai.com/v1"
    crab_guard_api_key: SecretStr = SecretStr("")
    crab_guard_model: str = ""
    crab_guard_timeout: float = Field(default=20, ge=1, le=60)
    crab_guard_min_confidence: float = Field(default=0.95, ge=0.95, le=1)
    clamav_host: str = ""
    clamav_port: int = 3310
    max_upload_bytes: int = 10 * 1024 * 1024
    max_pixels: int = 24_000_000
    rate_limit: int = 30

    @model_validator(mode="after")
    def select_bundled_classifier(self):
        endpoint = urlsplit(self.crab_guard_base_url)
        local_http = endpoint.scheme == "http" and endpoint.hostname in {"localhost", "127.0.0.1", "::1"}
        if (not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query
                or endpoint.fragment or (endpoint.scheme != "https" and not local_http)):
            raise ValueError("Crab guard requires HTTPS or a loopback HTTP endpoint without credentials, query, or fragment")
        if (self.app_env == "development" and self.use_bundled_classifier
                and not self.experimental_classifier.strip() and not self.model_manifest.strip()):
            self.experimental_classifier = str(
                Path(__file__).resolve().parents[1]
                / "runs/classify/crabs-yolov8n-2/weights/best.pt"
            )
        if self.experimental_crab_detector.strip() and (
            self.app_env != "development" or not self.experimental_classifier.strip()
        ):
            raise ValueError("The experimental crab detector requires a development species classifier")
        return self

    @property
    def origins(self) -> list[str]:
        return [s.strip() for s in self.allowed_origins.split(",") if s.strip()]

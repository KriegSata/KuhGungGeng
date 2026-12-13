from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", ".env.gemini"), env_file_encoding="utf-8", extra="ignore")
    app_env: str = "development"
    database_url: str = "sqlite:///./data/crab.db"
    data_dir: Path = Path("data")
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000"
    admin_api_key: str = ""
    model_manifest: str = ""
    experimental_classifier: str = ""
    experimental_crab_detector: str = ""
    experimental_crab_verifier: str = ""
    crab_verifier_threshold: float = Field(default=0.5, gt=0, le=1)
    crab_detection_confidence: float = Field(default=0.35, gt=0, le=1)
    use_bundled_classifier: bool = True
    live_pipeline_v2: bool = False
    live_gemini_enabled: bool = False
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = Field(default="gemini-4-hydrogen", pattern=r"^gemini-[a-z0-9.-]+$")
    live_classifier_device: str = 'cpu'
    live_detector_device: str = 'cpu'
    live_classify_interval: int = Field(default=3, ge=1, le=120)
    live_temporal_alpha: float = Field(default=.25, gt=0, le=1)
    live_species_confidence: float = Field(default=.80, ge=0, le=1)
    live_species_margin: float = Field(default=.20, ge=0, le=1)
    live_asian_shore_confidence: float = Field(default=.95, ge=0, le=1)
    live_asian_shore_margin: float = Field(default=.35, ge=0, le=1)
    live_species_detection_confidence: float = Field(default=.35, ge=0, le=1)
    live_minimum_updates: int = Field(default=3, ge=1, le=30)
    live_buffer_seconds: float = Field(default=0., ge=0, le=30, allow_inf_nan=False)
    live_track_high_thresh: float = Field(default=.35, gt=0, le=1)
    live_track_low_thresh: float = Field(default=.1, gt=0, le=1)
    live_new_track_thresh: float = Field(default=.45, gt=0, le=1)
    live_track_buffer: int = Field(default=10, ge=1, le=120)
    clamav_host: str = ""
    clamav_port: int = 3310
    max_upload_bytes: int = 10 * 1024 * 1024
    max_pixels: int = 24_000_000
    rate_limit: int = 30

    @model_validator(mode="after")
    def select_bundled_classifier(self):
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
        if self.experimental_crab_verifier and (self.app_env != "development" or not self.experimental_classifier):
            raise ValueError("The experimental crab verifier requires a development species classifier")
        return self

    @property
    def origins(self) -> list[str]:
        return [s.strip() for s in self.allowed_origins.split(",") if s.strip()]

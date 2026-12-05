"""Compatibility entry point for running the standard offline app on port 3000."""

from pathlib import Path

from backend.config import Settings
from backend.main import create_app


DATA = Path(__file__).resolve().parents[1] / "data" / "crab-preview"


def create_preview_app(data_dir=DATA):
    data_dir = Path(data_dir).resolve()
    return create_app(Settings(
        _env_file=None,
        app_env="development",
        data_dir=data_dir,
        database_url=f"sqlite:///{(data_dir / 'preview.db').as_posix()}",
    ))

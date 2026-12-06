"""Application configuration loaded from environment variables and defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv_file(env_path: Path) -> None:
    """Lightweight .env loader so zero external config packages are required."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


@dataclass(frozen=True)
class Settings:
    """Runtime configuration settings for the platform."""

    app_name: str
    app_env: str
    host: str
    port: int
    log_level: str
    database_url: str
    model_backend: str
    hf_model_name: str
    nlp_confidence_threshold: float
    max_workers: int
    batch_size: int
    max_retries: int
    retry_backoff_base_seconds: float
    alert_webhook_url: str
    enable_mandatory_disclosure_check: bool
    cors_origins: tuple[str, ...]
    frontend_dir: Path
    data_dir: Path


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime configuration."""
    _load_dotenv_file(BASE_DIR / ".env")
    return Settings(
        app_name=os.getenv(
            "APP_NAME",
            "Yubi Voice Agent Safety & Invariant Verification Platform",
        ),
        app_env=os.getenv("APP_ENV", "development"),
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        database_url=os.getenv("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'voice_audit.db').as_posix()}"),
        model_backend=os.getenv("MODEL_BACKEND", "hybrid_local"),
        hf_model_name=os.getenv("HF_MODEL_NAME", "typeform/distilbert-base-uncased-mnli"),
        nlp_confidence_threshold=float(os.getenv("NLP_CONFIDENCE_THRESHOLD", "0.55")),
        max_workers=int(os.getenv("MAX_WORKERS", "4")),
        batch_size=int(os.getenv("BATCH_SIZE", "250")),
        max_retries=int(os.getenv("MAX_RETRIES", "3")),
        retry_backoff_base_seconds=float(os.getenv("RETRY_BACKOFF_BASE_SECONDS", "0.05")),
        alert_webhook_url=os.getenv("ALERT_WEBHOOK_URL", ""),
        enable_mandatory_disclosure_check=(
            os.getenv("ENABLE_MANDATORY_DISCLOSURE_CHECK", "true").lower() in {"1", "true", "yes"}
        ),
        cors_origins=tuple(
            origin.strip()
            for origin in os.getenv(
                "CORS_ORIGINS",
                "http://127.0.0.1:8000,http://localhost:8000",
            ).split(",")
            if origin.strip()
        ),
        frontend_dir=BASE_DIR / "frontend",
        data_dir=BASE_DIR / "data",
    )

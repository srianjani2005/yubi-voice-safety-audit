"""FastAPI application factory wiring services, API routes, and static frontend."""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Optional

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.alerts.service import AlertService
from src.api.routes import router as api_router
from src.database.repository import AuditRepository
from src.detection.engine import PolicyDetectionEngine
from src.ingestion.service import ConversationIngestionService
from src.invariants.engine import InvariantVerificationEngine
from src.processing.audit_manager import AuditManager, BatchProcessor
from src.risk_scoring.engine import RiskScoringEngine
from src.utils.config import Settings, get_settings
from src.utils.logging_config import configure_logging


def create_app(
    database_url: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> FastAPI:
    """Create and configure a FastAPI instance with wired audit services."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    db_url = database_url or cfg.database_url
    repository = AuditRepository(database_url=db_url)
    ingestion_service = ConversationIngestionService()
    detection_engine = PolicyDetectionEngine(
        model_backend=cfg.model_backend,
        hf_model_name=cfg.hf_model_name,
        nlp_confidence_threshold=cfg.nlp_confidence_threshold,
        enable_mandatory_disclosure_check=cfg.enable_mandatory_disclosure_check,
    )
    invariant_engine = InvariantVerificationEngine()
    risk_engine = RiskScoringEngine()
    alert_service = AlertService(webhook_url=cfg.alert_webhook_url)

    audit_manager = AuditManager(
        repository=repository,
        ingestion_service=ingestion_service,
        detection_engine=detection_engine,
        invariant_engine=invariant_engine,
        risk_engine=risk_engine,
        alert_service=alert_service,
        max_retries=cfg.max_retries,
        retry_backoff_base_seconds=cfg.retry_backoff_base_seconds,
    )
    batch_processor = BatchProcessor(
        audit_manager=audit_manager,
        max_workers=cfg.max_workers,
        chunk_size=cfg.batch_size,
    )

    app = FastAPI(
        title=cfg.app_name,
        version="1.0.0",
        description="AI-powered Voice Agent Safety Auditing and Invariant Verification Platform",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

    @app.middleware("http")
    async def add_static_cache_headers(request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path in {"/", "/index.html"} or (
            path.startswith("/static/") and not path.startswith("/static/vendor/")
        ):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response

    app.state.settings = cfg
    app.state.repository = repository
    app.state.audit_manager = audit_manager
    app.state.batch_processor = batch_processor

    app.include_router(api_router)

    frontend_dir: Path = cfg.frontend_dir
    if frontend_dir.exists():
        static_dir = frontend_dir / "static"
        if static_dir.exists():
            app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

        @app.get("/", include_in_schema=False)
        @app.get("/index.html", include_in_schema=False)
        async def serve_dashboard() -> FileResponse:
            return FileResponse(str(frontend_dir / "index.html"))

    return app

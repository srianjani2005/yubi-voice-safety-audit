"""REST API endpoints for voice conversation ingestion, auditing, alerts, and reporting."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response

from src.alerts.service import ReportGenerator
from src.utils.schemas import AudioIngestionPayload, BatchConversationInput

router = APIRouter(prefix="/api/v1", tags=["Voice Safety Audit"])


def _services(request: Request):
    return (
        request.app.state.audit_manager,
        request.app.state.batch_processor,
        request.app.state.repository,
        request.app.state.settings,
    )


@router.get("/health")
async def health_check(request: Request) -> Dict[str, Any]:
    audit_manager, _, repository, settings = _services(request)
    metrics = await asyncio.to_thread(repository.get_metrics_summary)
    return {
        "status": "healthy",
        "service": settings.app_name,
        "model_backend": settings.model_backend,
        "registered_invariants": len(audit_manager.invariant_engine.registry),
        "total_audited": metrics["total_audited"],
    }


@router.post("/conversations", status_code=201)
async def ingest_conversation(
    request: Request,
    payload: Dict[str, Any] = Body(...),
) -> Dict[str, Any]:
    """Ingest and audit a single voice conversation transcript."""
    audit_manager, _, _, _ = _services(request)
    record = await asyncio.to_thread(audit_manager.audit_raw, payload)
    return record.model_dump()


@router.post("/conversations/batch", status_code=201)
async def ingest_conversation_batch(
    request: Request,
    payload: BatchConversationInput,
) -> Dict[str, Any]:
    """Ingest and audit a batch of voice conversations concurrently."""
    _, batch_processor, _, _ = _services(request)
    if not payload.conversations:
        raise HTTPException(status_code=400, detail="conversations list cannot be empty")
    summary = await asyncio.to_thread(
        batch_processor.process_batch,
        payload.conversations,
        payload.batch_id,
        payload.is_synthetic,
        True,
    )
    return {
        "job_id": summary["job_id"],
        "batch_id": summary["batch_id"],
        "total_submitted": summary["total_submitted"],
        "newly_audited": summary["newly_audited"],
        "duplicates_skipped": summary["duplicates_skipped"],
        "failed_count": summary["failed_count"],
        "elapsed_seconds": summary["elapsed_seconds"],
        "throughput_per_sec": summary["throughput_per_sec"],
        "results": [r.model_dump() for r in summary["records"]],
    }


@router.post("/conversations/audio", status_code=201)
async def ingest_audio_conversation(
    request: Request,
    payload: AudioIngestionPayload,
) -> Dict[str, Any]:
    """Ingest an audio recording reference via the configured ASR adapter."""
    audit_manager, _, _, _ = _services(request)
    record = await asyncio.to_thread(audit_manager.audit_audio, payload)
    return record.model_dump()


@router.get("/metrics")
async def get_metrics(request: Request) -> Dict[str, Any]:
    """Return aggregate compliance, risk distribution, and invariant metrics."""
    _, _, repository, _ = _services(request)
    return await asyncio.to_thread(repository.get_metrics_summary)


@router.get("/audits")
async def list_audits(
    request: Request,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    risk_level: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    audit_status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    is_synthetic: Optional[bool] = Query(default=None),
) -> Dict[str, Any]:
    """List audited conversations with search and multi-dimensional filtering."""
    _, _, repository, _ = _services(request)
    items, total = await asyncio.to_thread(
        repository.list_audits,
        limit,
        offset,
        risk_level,
        category,
        audit_status,
        search,
        date_from,
        date_to,
        is_synthetic,
    )
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@router.get("/audits/{conversation_id}")
async def get_audit_detail(request: Request, conversation_id: str) -> Dict[str, Any]:
    """Fetch complete conversation transcript, violations, invariants, and risk breakdown."""
    _, _, repository, _ = _services(request)
    record = await asyncio.to_thread(repository.get_audit_by_id, conversation_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Audit record not found")
    return record.model_dump()


@router.get("/alerts")
async def list_alerts(
    request: Request,
    acknowledged: Optional[bool] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> Dict[str, Any]:
    """List critical safety alerts."""
    _, _, repository, _ = _services(request)
    alerts = await asyncio.to_thread(repository.list_alerts, acknowledged, severity, limit)
    return {"total": len(alerts), "items": [a.model_dump() for a in alerts]}


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(request: Request, alert_id: str) -> Dict[str, Any]:
    """Acknowledge a critical safety alert."""
    _, _, repository, _ = _services(request)
    updated = await asyncio.to_thread(repository.acknowledge_alert, alert_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Alert not found")
    return {"alert_id": alert_id, "acknowledged": True}


@router.get("/invariants")
async def list_invariants(request: Request) -> Dict[str, Any]:
    """Return all registered safety and operational invariants."""
    audit_manager, _, _, _ = _services(request)
    return {
        "items": [
            {
                "invariant_id": inv.invariant_id,
                "name": inv.name,
                "description": inv.description,
                "severity": inv.severity.value,
            }
            for inv in audit_manager.invariant_engine.registry
        ]
    }


@router.get("/reports/csv")
async def download_csv_report(
    request: Request,
    risk_level: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
) -> Response:
    """Export filtered audit records as a downloadable CSV report."""
    _, _, repository, _ = _services(request)
    records = await asyncio.to_thread(
        repository.export_audits_for_report,
        risk_level,
        category,
        date_from,
        date_to,
    )
    csv_content = ReportGenerator.generate_csv_report(records)
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="yubi_voice_safety_audit_report.csv"'
        },
    )


@router.get("/reports/summary")
async def get_summary_report(request: Request) -> Dict[str, Any]:
    """Return a structured JSON summary report for the audited workload."""
    _, _, repository, _ = _services(request)
    metrics = await asyncio.to_thread(repository.get_metrics_summary)
    alerts = await asyncio.to_thread(repository.list_alerts, None, None, 50)
    return ReportGenerator.generate_summary_report(metrics, alerts)


@router.post("/simulate/seed-sample")
async def seed_sample_dataset(request: Request) -> Dict[str, Any]:
    """Load and audit the bundled synthetic sample evaluation conversations."""
    _, batch_processor, _, settings = _services(request)
    sample_path = settings.data_dir / "sample_conversations.json"
    if not sample_path.exists():
        raise HTTPException(status_code=404, detail="Sample dataset file not found")
    raw_items: List[Dict[str, Any]] = json.loads(sample_path.read_text(encoding="utf-8"))
    summary = await asyncio.to_thread(
        batch_processor.process_batch,
        raw_items,
        "SAMPLE-SEED-BATCH",
        True,
        True,
    )
    return {
        "job_id": summary["job_id"],
        "total_submitted": summary["total_submitted"],
        "newly_audited": summary["newly_audited"],
        "duplicates_skipped": summary["duplicates_skipped"],
        "elapsed_seconds": summary["elapsed_seconds"],
    }

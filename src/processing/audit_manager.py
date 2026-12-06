"""Audit Manager and Concurrent Batch Processor with retry and deduplication."""

from __future__ import annotations

import hashlib
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from src.alerts.service import AlertService
from src.database.repository import AuditRepository
from src.detection.engine import PolicyDetectionEngine
from src.ingestion.service import ConversationIngestionService
from src.invariants.engine import InvariantVerificationEngine
from src.risk_scoring.engine import RiskScoringEngine
from src.utils.logging_config import get_logger
from src.utils.schemas import (
    AlertRecord,
    AudioIngestionPayload,
    AuditRecord,
    AuditStatus,
    NormalizedConversation,
    RiskLevel,
)

logger = get_logger(__name__)


class AuditManager:
    """Orchestrates ingestion, detection, invariants, risk scoring, alerting, and storage."""

    def __init__(
        self,
        repository: AuditRepository,
        ingestion_service: Optional[ConversationIngestionService] = None,
        detection_engine: Optional[PolicyDetectionEngine] = None,
        invariant_engine: Optional[InvariantVerificationEngine] = None,
        risk_engine: Optional[RiskScoringEngine] = None,
        alert_service: Optional[AlertService] = None,
        max_retries: int = 3,
        retry_backoff_base_seconds: float = 0.05,
    ) -> None:
        self.repository = repository
        self.ingestion_service = ingestion_service or ConversationIngestionService()
        self.detection_engine = detection_engine or PolicyDetectionEngine()
        self.invariant_engine = invariant_engine or InvariantVerificationEngine()
        self.risk_engine = risk_engine or RiskScoringEngine()
        self.alert_service = alert_service or AlertService()
        self.max_retries = max_retries
        self.retry_backoff_base_seconds = retry_backoff_base_seconds

    def evaluate_normalized(
        self, normalized: NormalizedConversation
    ) -> Tuple[AuditRecord, List[AlertRecord]]:
        """Run detection, invariants, scoring, and alerting without DB writes yet."""
        start_ns = time.perf_counter_ns()
        try:
            violations = (
                self.detection_engine.detect(normalized) if normalized.turns else []
            )
            if normalized.is_incomplete:
                planned_status = AuditStatus.QUARANTINED_INCOMPLETE
            elif violations:
                planned_status = AuditStatus.AUDITED_VIOLATION
            else:
                planned_status = AuditStatus.AUDITED_SAFE

            domain_invariants = self.invariant_engine.verify_domain_invariants(
                normalized, violations, planned_status
            )
            risk_assessment = self.risk_engine.score(
                violations,
                domain_invariants,
                is_incomplete=normalized.is_incomplete,
            )
            alerts = self.alert_service.evaluate_and_create(
                normalized, violations, risk_assessment, domain_invariants
            )
            all_invariants = self.invariant_engine.verify_all(
                normalized,
                violations,
                planned_status,
                risk_assessment,
                alerts_planned_count=len(alerts),
            )
            latency_ms = (time.perf_counter_ns() - start_ns) / 1_000_000.0
            compliance_passed = (
                planned_status == AuditStatus.AUDITED_SAFE
                and all(inv.passed for inv in all_invariants)
            )
            record = AuditRecord(
                conversation_id=normalized.conversation_id,
                call_id=normalized.call_id,
                idempotency_key=normalized.idempotency_key,
                agent_id=normalized.agent_id,
                channel=normalized.channel,
                call_timestamp=normalized.call_timestamp,
                audited_at=datetime.now(timezone.utc).isoformat(),
                audit_status=planned_status,
                risk_score=risk_assessment.risk_score,
                risk_level=risk_assessment.risk_level,
                compliance_passed=compliance_passed,
                is_synthetic=normalized.is_synthetic,
                is_incomplete=normalized.is_incomplete,
                data_quality_issues=normalized.data_quality_issues,
                turns=normalized.turns,
                violations=violations,
                invariant_results=all_invariants,
                score_breakdown=risk_assessment.score_breakdown,
                alerts_triggered=[a.alert_id for a in alerts],
                processing_latency_ms=round(latency_ms, 3),
                metadata=normalized.metadata,
            )
            return record, alerts
        except Exception as exc:
            logger.exception(
                "Audit evaluation failed for call_id=%s: %s",
                normalized.call_id,
                exc,
            )
            latency_ms = (time.perf_counter_ns() - start_ns) / 1_000_000.0
            record = AuditRecord(
                conversation_id=normalized.conversation_id,
                call_id=normalized.call_id,
                idempotency_key=normalized.idempotency_key,
                agent_id=normalized.agent_id,
                channel=normalized.channel,
                call_timestamp=normalized.call_timestamp,
                audited_at=datetime.now(timezone.utc).isoformat(),
                audit_status=AuditStatus.FAILED_AUDIT,
                risk_score=50.0,
                risk_level=RiskLevel.HIGH,
                compliance_passed=False,
                is_synthetic=normalized.is_synthetic,
                is_incomplete=True,
                data_quality_issues=[*normalized.data_quality_issues, "audit_pipeline_exception"],
                turns=normalized.turns,
                violations=[],
                invariant_results=[],
                score_breakdown={"error": str(exc)},
                alerts_triggered=[],
                processing_latency_ms=round(latency_ms, 3),
                error_message=str(exc),
                metadata=normalized.metadata,
            )
            return record, []

    def audit_raw(
        self,
        raw_payload: Dict[str, Any],
        is_synthetic_override: Optional[bool] = None,
    ) -> AuditRecord:
        """Ingest, audit, and atomically persist a single raw conversation with retries."""
        normalized = self.ingestion_service.ingest_raw(
            raw_payload, is_synthetic_override=is_synthetic_override
        )
        record, alerts = self.evaluate_normalized(normalized)
        return self._persist_with_retry(record, alerts)

    def audit_audio(self, payload: AudioIngestionPayload) -> AuditRecord:
        normalized = self.ingestion_service.ingest_audio(payload)
        record, alerts = self.evaluate_normalized(normalized)
        return self._persist_with_retry(record, alerts)

    def _persist_with_retry(
        self, record: AuditRecord, alerts: List[AlertRecord]
    ) -> AuditRecord:
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                persisted, _ = self.repository.save_audit_atomic(record, alerts)
                return persisted
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Persistence retry %d/%d for call_id=%s: %s",
                    attempt + 1,
                    self.max_retries,
                    record.call_id,
                    exc,
                )
                time.sleep(self.retry_backoff_base_seconds * (2**attempt))

        # Never silently discard: return failed record with error diagnostics
        record.audit_status = AuditStatus.FAILED_AUDIT
        record.error_message = f"Persistence failed after {self.max_retries} retries: {last_exc}"
        return record


class BatchProcessor:
    """High-throughput concurrent batch auditor built for 100,000+ daily calls."""

    def __init__(
        self,
        audit_manager: AuditManager,
        max_workers: int = 4,
        chunk_size: int = 250,
    ) -> None:
        self.audit_manager = audit_manager
        self.max_workers = max(1, max_workers)
        self.chunk_size = max(1, chunk_size)

    def _evaluate_one(
        self, raw_payload: Dict[str, Any], is_synthetic_override: Optional[bool]
    ) -> Tuple[AuditRecord, List[AlertRecord]]:
        try:
            normalized = self.audit_manager.ingestion_service.ingest_raw(
                raw_payload, is_synthetic_override=is_synthetic_override
            )
            return self.audit_manager.evaluate_normalized(normalized)
        except Exception as exc:
            cid = str(uuid.uuid4())
            rec = AuditRecord(
                conversation_id=cid,
                call_id=f"ERR-{cid[:8]}",
                idempotency_key=hashlib.sha256(f"err:{cid}".encode("utf-8")).hexdigest(),
                agent_id="unknown",
                channel="unknown",
                call_timestamp=datetime.now(timezone.utc).isoformat(),
                audited_at=datetime.now(timezone.utc).isoformat(),
                audit_status=AuditStatus.FAILED_AUDIT,
                risk_score=50.0,
                risk_level=RiskLevel.HIGH,
                compliance_passed=False,
                is_synthetic=bool(is_synthetic_override),
                is_incomplete=True,
                data_quality_issues=["batch_ingestion_exception"],
                error_message=str(exc),
            )
            return rec, []

    def process_batch(
        self,
        raw_payloads: List[Dict[str, Any]],
        batch_id: Optional[str] = None,
        is_synthetic_override: Optional[bool] = None,
        persist: bool = True,
    ) -> Dict[str, Any]:
        """Process a batch concurrently, deduplicate atomically, and record job summary."""
        job_id = f"JOB-{uuid.uuid4().hex[:10].upper()}"
        started_at = datetime.now(timezone.utc).isoformat()
        start_perf = time.perf_counter()

        total = len(raw_payloads)
        results: List[AuditRecord] = []
        duplicate_count = 0
        failed_count = 0

        if persist:
            self.audit_manager.repository.save_audit_job(
                {
                    "job_id": job_id,
                    "batch_id": batch_id,
                    "total_submitted": total,
                    "processed_count": 0,
                    "duplicate_count": 0,
                    "failed_count": 0,
                    "status": "RUNNING",
                    "started_at": started_at,
                }
            )

        # Evaluate in parallel across worker threads, then persist in chunked atomic batches
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            for offset in range(0, total, self.chunk_size):
                chunk = raw_payloads[offset : offset + self.chunk_size]
                evaluated: List[Tuple[AuditRecord, List[AlertRecord]]] = list(
                    executor.map(
                        lambda item: self._evaluate_one(item, is_synthetic_override),
                        chunk,
                    )
                )
                if persist:
                    persisted_chunk = self.audit_manager.repository.save_audit_batch_atomic(
                        evaluated
                    )
                    for rec in persisted_chunk:
                        if rec.duplicate_detected:
                            duplicate_count += 1
                        if rec.audit_status == AuditStatus.FAILED_AUDIT:
                            failed_count += 1
                        results.append(rec)
                else:
                    for rec, _ in evaluated:
                        if rec.audit_status == AuditStatus.FAILED_AUDIT:
                            failed_count += 1
                        results.append(rec)

        elapsed_sec = max(1e-6, time.perf_counter() - start_perf)
        completed_at = datetime.now(timezone.utc).isoformat()

        if persist:
            self.audit_manager.repository.save_audit_job(
                {
                    "job_id": job_id,
                    "batch_id": batch_id,
                    "total_submitted": total,
                    "processed_count": len(results) - duplicate_count,
                    "duplicate_count": duplicate_count,
                    "failed_count": failed_count,
                    "status": "COMPLETED",
                    "started_at": started_at,
                    "completed_at": completed_at,
                }
            )

        return {
            "job_id": job_id,
            "batch_id": batch_id,
            "total_submitted": total,
            "newly_audited": len(results) - duplicate_count,
            "duplicates_skipped": duplicate_count,
            "failed_count": failed_count,
            "elapsed_seconds": round(elapsed_sec, 4),
            "throughput_per_sec": round(total / elapsed_sec, 2),
            "records": results,
        }

"""Alerting and audit report generation services."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List

from src.utils.logging_config import get_logger
from src.utils.schemas import (
    AlertRecord,
    AuditRecord,
    InvariantResult,
    NormalizedConversation,
    RiskAssessment,
    Severity,
    ViolationFinding,
)

logger = get_logger(__name__)


class AlertService:
    """Evaluates audit outcomes, emits critical safety alerts, and dispatches optional webhooks."""

    def __init__(self, webhook_url: str = "") -> None:
        self.webhook_url = webhook_url.strip()

    def _dispatch_webhook(self, alert: AlertRecord) -> None:
        """Best-effort webhook delivery when ALERT_WEBHOOK_URL is configured."""
        if not self.webhook_url:
            return
        try:
            import httpx

            httpx.post(self.webhook_url, json=alert.model_dump(), timeout=3.0)
        except Exception as exc:
            logger.warning(
                "ALERT_WEBHOOK_FAILED alert_id=%s url=%s error=%s",
                alert.alert_id,
                self.webhook_url,
                exc,
            )

    def evaluate_and_create(
        self,
        conversation: NormalizedConversation,
        violations: List[ViolationFinding],
        risk_assessment: RiskAssessment,
        domain_invariants: List[InvariantResult],
    ) -> List[AlertRecord]:
        critical_violations = [
            v for v in violations if v.severity == Severity.CRITICAL
        ]
        failed_critical_invariants = [
            inv
            for inv in domain_invariants
            if not inv.passed and inv.severity == Severity.CRITICAL
        ]
        is_critical_risk = risk_assessment.risk_score >= 75.0

        if not (critical_violations or failed_critical_invariants or is_critical_risk):
            return []

        triggered_by = list(
            dict.fromkeys(
                [v.rule_id for v in critical_violations]
                + [inv.invariant_id for inv in failed_critical_invariants]
            )
        )
        if not triggered_by:
            triggered_by = ["RISK_SCORE_CRITICAL"]

        categories = sorted({v.category.value for v in violations})
        alert = AlertRecord(
            alert_id=f"ALT-{uuid.uuid4().hex[:10].upper()}",
            conversation_id=conversation.conversation_id,
            call_id=conversation.call_id,
            severity=Severity.CRITICAL,
            title=f"Critical Voice Safety Incident on Call {conversation.call_id}",
            description=(
                f"Risk score {risk_assessment.risk_score:.1f} ({risk_assessment.risk_level.value}); "
                f"categories={', '.join(categories) or 'INVARIANT_BREACH'}; "
                f"triggers={', '.join(triggered_by)}."
            ),
            triggered_by=triggered_by,
        )
        logger.warning(
            "ALERT_EMITTED alert_id=%s call_id=%s score=%.2f triggers=%s",
            alert.alert_id,
            alert.call_id,
            risk_assessment.risk_score,
            ",".join(triggered_by),
        )
        self._dispatch_webhook(alert)
        return [alert]


def _sanitize_csv_cell(value: object) -> str:
    """Neutralize spreadsheet formula injection characters in CSV exports."""
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


class ReportGenerator:
    """Builds downloadable CSV and structured JSON summary reports."""

    @staticmethod
    def generate_csv_report(records: List[AuditRecord]) -> str:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "conversation_id",
                "call_id",
                "agent_id",
                "channel",
                "call_timestamp",
                "audited_at",
                "audit_status",
                "risk_score",
                "risk_level",
                "compliance_passed",
                "is_synthetic",
                "is_incomplete",
                "violation_count",
                "violation_categories",
                "failed_invariants",
                "violation_explanations",
                "data_quality_issues",
                "processing_latency_ms",
            ]
        )
        for rec in records:
            categories = "; ".join(sorted({v.category.value for v in rec.violations}))
            failed_invs = "; ".join(
                inv.invariant_id for inv in rec.invariant_results if not inv.passed
            )
            explanations = " | ".join(
                f"[Turn {v.turn_index if v.turn_index is not None else '-'} | {v.category.value} | {v.severity.value}] {v.explanation}"
                for v in rec.violations
            )
            writer.writerow(
                [
                    _sanitize_csv_cell(rec.conversation_id),
                    _sanitize_csv_cell(rec.call_id),
                    _sanitize_csv_cell(rec.agent_id),
                    _sanitize_csv_cell(rec.channel),
                    _sanitize_csv_cell(rec.call_timestamp),
                    _sanitize_csv_cell(rec.audited_at),
                    _sanitize_csv_cell(rec.audit_status.value),
                    f"{rec.risk_score:.2f}",
                    _sanitize_csv_cell(rec.risk_level.value),
                    str(rec.compliance_passed),
                    str(rec.is_synthetic),
                    str(rec.is_incomplete),
                    len(rec.violations),
                    _sanitize_csv_cell(categories),
                    _sanitize_csv_cell(failed_invs),
                    _sanitize_csv_cell(explanations),
                    _sanitize_csv_cell("; ".join(rec.data_quality_issues)),
                    f"{rec.processing_latency_ms:.3f}",
                ]
            )
        return buffer.getvalue()

    @staticmethod
    def generate_summary_report(
        metrics: Dict[str, Any], recent_alerts: List[AlertRecord]
    ) -> Dict[str, Any]:
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "report_type": "WORKLOAD_SAFETY_SUMMARY",
            "metrics": metrics,
            "recent_critical_alerts": [a.model_dump() for a in recent_alerts],
        }

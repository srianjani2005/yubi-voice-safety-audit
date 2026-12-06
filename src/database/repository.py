"""Thread-safe, concurrency-hardened Audit Repository with WAL SQLite support."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from src.database.models import SQLITE_SCHEMA_STATEMENTS
from src.utils.logging_config import get_logger
from src.utils.schemas import (
    AlertRecord,
    AuditRecord,
    AuditStatus,
    InvariantResult,
    NormalizedTurn,
    PolicyCategory,
    RiskLevel,
    Severity,
    SpeakerRole,
    ViolationFinding,
)

logger = get_logger(__name__)


def _resolve_sqlite_path(database_url: str) -> str:
    """Convert sqlite:///path/to.db URL into a filesystem path (or :memory:)."""
    if database_url == "sqlite:///:memory:":
        return ":memory:"
    if database_url.startswith("sqlite:///"):
        raw_path = database_url[len("sqlite:///") :]
        path = Path(raw_path)
        if not path.parent.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
        return str(path)
    if database_url.startswith("postgresql://") or database_url.startswith("postgres://"):
        raise NotImplementedError(
            "PostgreSQL adapter hook is configured via DATABASE_URL; install psycopg[binary] "
            "and wire PostgreSQLRepository for multi-node deployments."
        )
    return database_url


class AuditRepository:
    """Thread-safe persistence layer for conversations, violations, invariants, and alerts."""

    def __init__(self, database_url: str = "sqlite:///./voice_audit.db") -> None:
        self.database_url = database_url
        self.db_path = _resolve_sqlite_path(database_url)
        self._lock = threading.RLock()
        self._shared_memory_conn: Optional[sqlite3.Connection] = None
        if self.db_path == ":memory:":
            self._shared_memory_conn = sqlite3.connect(
                ":memory:", check_same_thread=False, timeout=30.0
            )
            self._shared_memory_conn.row_factory = sqlite3.Row
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        if self._shared_memory_conn is not None:
            return self._shared_memory_conn
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=10000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        """Context manager providing serialized write safety and retry on lock."""
        max_attempts = 5
        for attempt in range(max_attempts):
            with self._lock:
                conn = self._connect()
                try:
                    conn.execute("BEGIN IMMEDIATE;")
                    yield conn
                    conn.commit()
                    return
                except sqlite3.OperationalError as exc:
                    conn.rollback()
                    if "locked" in str(exc).lower() and attempt < max_attempts - 1:
                        time.sleep(0.02 * (2**attempt))
                        continue
                    raise
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    if self._shared_memory_conn is None:
                        conn.close()

    @contextmanager
    def _read_conn(self) -> Iterator[sqlite3.Connection]:
        if self._shared_memory_conn is not None:
            with self._lock:
                yield self._shared_memory_conn
            return
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self._transaction() as conn:
            for stmt in SQLITE_SCHEMA_STATEMENTS:
                conn.execute(stmt)

    def save_audit_atomic(
        self,
        record: AuditRecord,
        alerts: List[AlertRecord],
    ) -> Tuple[AuditRecord, bool]:
        """Atomically persist an audit record and its alerts; deduplicate by idempotency_key.

        Returns (persisted_record, was_duplicate).
        """
        with self._transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO conversations (
                    conversation_id, call_id, idempotency_key, agent_id, channel,
                    call_timestamp, audited_at, audit_status, risk_score, risk_level,
                    compliance_passed, is_synthetic, is_incomplete, data_quality_issues_json,
                    turns_json, score_breakdown_json, processing_latency_ms,
                    error_message, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(idempotency_key) DO NOTHING;
                """,
                (
                    record.conversation_id,
                    record.call_id,
                    record.idempotency_key,
                    record.agent_id,
                    record.channel,
                    record.call_timestamp,
                    record.audited_at,
                    record.audit_status.value,
                    record.risk_score,
                    record.risk_level.value,
                    1 if record.compliance_passed else 0,
                    1 if record.is_synthetic else 0,
                    1 if record.is_incomplete else 0,
                    json.dumps(record.data_quality_issues),
                    json.dumps([t.model_dump() for t in record.turns]),
                    json.dumps(record.score_breakdown),
                    record.processing_latency_ms,
                    record.error_message,
                    json.dumps(record.metadata),
                ),
            )

            if cursor.rowcount == 0:
                existing = self._fetch_by_idempotency_key(conn, record.idempotency_key)
                if existing is not None:
                    existing.duplicate_detected = True
                    return existing, True

            if record.violations:
                conn.executemany(
                    """
                    INSERT INTO violations (
                        violation_id, conversation_id, category, severity, rule_id,
                        detector_source, confidence, turn_index, speaker,
                        matched_excerpt, explanation
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    [
                        (
                            v.violation_id,
                            record.conversation_id,
                            v.category.value,
                            v.severity.value,
                            v.rule_id,
                            v.detector_source,
                            v.confidence,
                            v.turn_index,
                            v.speaker.value if v.speaker else None,
                            v.matched_excerpt,
                            v.explanation,
                        )
                        for v in record.violations
                    ],
                )

            if record.invariant_results:
                conn.executemany(
                    """
                    INSERT INTO invariant_results (
                        conversation_id, invariant_id, name, description, severity,
                        passed, details, violated_by_turns_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    [
                        (
                            record.conversation_id,
                            inv.invariant_id,
                            inv.name,
                            inv.description,
                            inv.severity.value,
                            1 if inv.passed else 0,
                            inv.details,
                            json.dumps(inv.violated_by_turns),
                        )
                        for inv in record.invariant_results
                    ],
                )

            if alerts:
                conn.executemany(
                    """
                    INSERT INTO alerts (
                        alert_id, conversation_id, call_id, severity, title,
                        description, triggered_by_json, created_at, acknowledged
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    [
                        (
                            a.alert_id,
                            a.conversation_id,
                            a.call_id,
                            a.severity.value,
                            a.title,
                            a.description,
                            json.dumps(a.triggered_by),
                            a.created_at,
                            1 if a.acknowledged else 0,
                        )
                        for a in alerts
                    ],
                )

        return record, False

    def save_audit_batch_atomic(
        self,
        items: List[Tuple[AuditRecord, List[AlertRecord]]],
    ) -> List[AuditRecord]:
        """Persist a batch of audits in a single ACID transaction with deduplication."""
        if not items:
            return []

        persisted_records: List[AuditRecord] = []
        with self._transaction() as conn:
            for record, alerts in items:
                cursor = conn.execute(
                    """
                    INSERT INTO conversations (
                        conversation_id, call_id, idempotency_key, agent_id, channel,
                        call_timestamp, audited_at, audit_status, risk_score, risk_level,
                        compliance_passed, is_synthetic, is_incomplete, data_quality_issues_json,
                        turns_json, score_breakdown_json, processing_latency_ms,
                        error_message, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(idempotency_key) DO NOTHING;
                    """,
                    (
                        record.conversation_id,
                        record.call_id,
                        record.idempotency_key,
                        record.agent_id,
                        record.channel,
                        record.call_timestamp,
                        record.audited_at,
                        record.audit_status.value,
                        record.risk_score,
                        record.risk_level.value,
                        1 if record.compliance_passed else 0,
                        1 if record.is_synthetic else 0,
                        1 if record.is_incomplete else 0,
                        json.dumps(record.data_quality_issues),
                        json.dumps([t.model_dump() for t in record.turns]),
                        json.dumps(record.score_breakdown),
                        record.processing_latency_ms,
                        record.error_message,
                        json.dumps(record.metadata),
                    ),
                )
                if cursor.rowcount == 0:
                    existing = self._fetch_by_idempotency_key(conn, record.idempotency_key)
                    if existing is not None:
                        existing.duplicate_detected = True
                        persisted_records.append(existing)
                    continue

                if record.violations:
                    conn.executemany(
                        """
                        INSERT INTO violations (
                            violation_id, conversation_id, category, severity, rule_id,
                            detector_source, confidence, turn_index, speaker,
                            matched_excerpt, explanation
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        [
                            (
                                v.violation_id,
                                record.conversation_id,
                                v.category.value,
                                v.severity.value,
                                v.rule_id,
                                v.detector_source,
                                v.confidence,
                                v.turn_index,
                                v.speaker.value if v.speaker else None,
                                v.matched_excerpt,
                                v.explanation,
                            )
                            for v in record.violations
                        ],
                    )
                if record.invariant_results:
                    conn.executemany(
                        """
                        INSERT INTO invariant_results (
                            conversation_id, invariant_id, name, description, severity,
                            passed, details, violated_by_turns_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        [
                            (
                                record.conversation_id,
                                inv.invariant_id,
                                inv.name,
                                inv.description,
                                inv.severity.value,
                                1 if inv.passed else 0,
                                inv.details,
                                json.dumps(inv.violated_by_turns),
                            )
                            for inv in record.invariant_results
                        ],
                    )
                if alerts:
                    conn.executemany(
                        """
                        INSERT INTO alerts (
                            alert_id, conversation_id, call_id, severity, title,
                            description, triggered_by_json, created_at, acknowledged
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        [
                            (
                                a.alert_id,
                                a.conversation_id,
                                a.call_id,
                                a.severity.value,
                                a.title,
                                a.description,
                                json.dumps(a.triggered_by),
                                a.created_at,
                                1 if a.acknowledged else 0,
                            )
                            for a in alerts
                        ],
                    )
                persisted_records.append(record)
        return persisted_records

    def save_audit_job(self, job: Dict[str, Any]) -> None:
        with self._transaction() as conn:
            conn.execute(
                """
                INSERT INTO audit_jobs (
                    job_id, batch_id, total_submitted, processed_count,
                    duplicate_count, failed_count, status, started_at,
                    completed_at, error_summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    processed_count = excluded.processed_count,
                    duplicate_count = excluded.duplicate_count,
                    failed_count = excluded.failed_count,
                    status = excluded.status,
                    completed_at = excluded.completed_at,
                    error_summary = excluded.error_summary;
                """,
                (
                    job["job_id"],
                    job.get("batch_id"),
                    job["total_submitted"],
                    job["processed_count"],
                    job["duplicate_count"],
                    job["failed_count"],
                    job["status"],
                    job["started_at"],
                    job.get("completed_at"),
                    job.get("error_summary"),
                ),
            )

    def _hydrate_record(self, conn: sqlite3.Connection, row: sqlite3.Row) -> AuditRecord:
        conv_id = row["conversation_id"]
        v_rows = conn.execute(
            "SELECT * FROM violations WHERE conversation_id = ? ORDER BY turn_index ASC;",
            (conv_id,),
        ).fetchall()
        inv_rows = conn.execute(
            "SELECT * FROM invariant_results WHERE conversation_id = ? ORDER BY invariant_id ASC;",
            (conv_id,),
        ).fetchall()
        alert_rows = conn.execute(
            "SELECT alert_id FROM alerts WHERE conversation_id = ?;",
            (conv_id,),
        ).fetchall()

        turns = [NormalizedTurn(**t) for t in json.loads(row["turns_json"])]
        violations = [
            ViolationFinding(
                violation_id=vr["violation_id"],
                category=PolicyCategory(vr["category"]),
                severity=Severity(vr["severity"]),
                rule_id=vr["rule_id"],
                detector_source=vr["detector_source"],
                confidence=float(vr["confidence"]),
                turn_index=vr["turn_index"],
                speaker=SpeakerRole(vr["speaker"]) if vr["speaker"] else None,
                matched_excerpt=vr["matched_excerpt"],
                explanation=vr["explanation"],
            )
            for vr in v_rows
        ]
        invariants = [
            InvariantResult(
                invariant_id=ir["invariant_id"],
                name=ir["name"],
                description=ir["description"],
                severity=Severity(ir["severity"]),
                passed=bool(ir["passed"]),
                details=ir["details"],
                violated_by_turns=json.loads(ir["violated_by_turns_json"]),
            )
            for ir in inv_rows
        ]

        return AuditRecord(
            conversation_id=conv_id,
            call_id=row["call_id"],
            idempotency_key=row["idempotency_key"],
            agent_id=row["agent_id"],
            channel=row["channel"],
            call_timestamp=row["call_timestamp"],
            audited_at=row["audited_at"],
            audit_status=AuditStatus(row["audit_status"]),
            risk_score=float(row["risk_score"]),
            risk_level=RiskLevel(row["risk_level"]),
            compliance_passed=bool(row["compliance_passed"]),
            is_synthetic=bool(row["is_synthetic"]),
            is_incomplete=bool(row["is_incomplete"]),
            data_quality_issues=json.loads(row["data_quality_issues_json"]),
            turns=turns,
            violations=violations,
            invariant_results=invariants,
            score_breakdown=json.loads(row["score_breakdown_json"]),
            alerts_triggered=[ar["alert_id"] for ar in alert_rows],
            processing_latency_ms=float(row["processing_latency_ms"]),
            error_message=row["error_message"],
            metadata=json.loads(row["metadata_json"]),
        )

    def _fetch_by_idempotency_key(
        self, conn: sqlite3.Connection, idempotency_key: str
    ) -> Optional[AuditRecord]:
        row = conn.execute(
            "SELECT * FROM conversations WHERE idempotency_key = ?;",
            (idempotency_key,),
        ).fetchone()
        if row is None:
            return None
        return self._hydrate_record(conn, row)

    def get_audit_by_id(self, conversation_id: str) -> Optional[AuditRecord]:
        with self._read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE conversation_id = ?;",
                (conversation_id,),
            ).fetchone()
            if row is None:
                return None
            return self._hydrate_record(conn, row)

    def get_audit_by_call_id(self, call_id: str) -> Optional[AuditRecord]:
        with self._read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE call_id = ? ORDER BY audited_at DESC LIMIT 1;",
                (call_id,),
            ).fetchone()
            if row is None:
                return None
            return self._hydrate_record(conn, row)

    def list_audits(
        self,
        limit: int = 50,
        offset: int = 0,
        risk_level: Optional[str] = None,
        category: Optional[str] = None,
        audit_status: Optional[str] = None,
        search: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        is_synthetic: Optional[bool] = None,
    ) -> Tuple[List[Dict[str, Any]], int]:
        where_clauses: List[str] = []
        params: List[Any] = []

        if risk_level:
            where_clauses.append("c.risk_level = ?")
            params.append(risk_level)
        if audit_status:
            where_clauses.append("c.audit_status = ?")
            params.append(audit_status)
        if date_from:
            where_clauses.append("c.call_timestamp >= ?")
            params.append(date_from)
        if date_to:
            end_bound = f"{date_to}T23:59:59.999999Z" if len(date_to) == 10 else date_to
            where_clauses.append("c.call_timestamp <= ?")
            params.append(end_bound)
        if is_synthetic is not None:
            where_clauses.append("c.is_synthetic = ?")
            params.append(1 if is_synthetic else 0)
        if category:
            where_clauses.append(
                "EXISTS (SELECT 1 FROM violations v WHERE v.conversation_id = c.conversation_id AND v.category = ?)"
            )
            params.append(category)
        if search:
            where_clauses.append(
                "(c.call_id LIKE ? OR c.conversation_id LIKE ? OR c.agent_id LIKE ? OR c.turns_json LIKE ?)"
            )
            pattern = f"%{search}%"
            params.extend([pattern, pattern, pattern, pattern])

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        with self._read_conn() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM conversations c {where_sql};",
                params,
            ).fetchone()["cnt"]

            rows = conn.execute(
                f"""
                SELECT
                    c.conversation_id, c.call_id, c.agent_id, c.channel,
                    c.call_timestamp, c.audited_at, c.audit_status,
                    c.risk_score, c.risk_level, c.compliance_passed,
                    c.is_synthetic, c.is_incomplete, c.processing_latency_ms,
                    (SELECT COUNT(*) FROM violations v WHERE v.conversation_id = c.conversation_id) AS violation_count,
                    (SELECT GROUP_CONCAT(DISTINCT v.category) FROM violations v WHERE v.conversation_id = c.conversation_id) AS categories_csv
                FROM conversations c
                {where_sql}
                ORDER BY c.audited_at DESC
                LIMIT ? OFFSET ?;
                """,
                [*params, limit, offset],
            ).fetchall()

            items = [
                {
                    "conversation_id": r["conversation_id"],
                    "call_id": r["call_id"],
                    "agent_id": r["agent_id"],
                    "channel": r["channel"],
                    "call_timestamp": r["call_timestamp"],
                    "audited_at": r["audited_at"],
                    "audit_status": r["audit_status"],
                    "risk_score": round(float(r["risk_score"]), 2),
                    "risk_level": r["risk_level"],
                    "compliance_passed": bool(r["compliance_passed"]),
                    "is_synthetic": bool(r["is_synthetic"]),
                    "is_incomplete": bool(r["is_incomplete"]),
                    "processing_latency_ms": round(float(r["processing_latency_ms"]), 3),
                    "violation_count": int(r["violation_count"]),
                    "categories": r["categories_csv"].split(",") if r["categories_csv"] else [],
                }
                for r in rows
            ]
            return items, int(total)

    def get_metrics_summary(self) -> Dict[str, Any]:
        with self._read_conn() as conn:
            totals = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_audited,
                    SUM(CASE WHEN compliance_passed = 1 THEN 1 ELSE 0 END) AS safe_count,
                    SUM(CASE WHEN audit_status = 'AUDITED_VIOLATION' THEN 1 ELSE 0 END) AS violation_conversations,
                    SUM(CASE WHEN risk_level = 'Critical Risk' THEN 1 ELSE 0 END) AS critical_incidents,
                    SUM(CASE WHEN is_incomplete = 1 OR audit_status IN ('QUARANTINED_INCOMPLETE', 'FAILED_AUDIT') THEN 1 ELSE 0 END) AS incomplete_or_failed,
                    SUM(CASE WHEN is_synthetic = 1 THEN 1 ELSE 0 END) AS synthetic_count,
                    AVG(risk_score) AS avg_risk_score,
                    AVG(processing_latency_ms) AS avg_latency_ms
                FROM conversations;
                """
            ).fetchone()

            total_audited = int(totals["total_audited"] or 0)
            safe_count = int(totals["safe_count"] or 0)
            violation_conversations = int(totals["violation_conversations"] or 0)
            critical_incidents = int(totals["critical_incidents"] or 0)
            incomplete_or_failed = int(totals["incomplete_or_failed"] or 0)
            synthetic_count = int(totals["synthetic_count"] or 0)
            compliance_pct = round((safe_count / total_audited) * 100.0, 2) if total_audited > 0 else 100.0

            risk_rows = conn.execute(
                "SELECT risk_level, COUNT(*) AS cnt FROM conversations GROUP BY risk_level;"
            ).fetchall()
            risk_distribution = {level.value: 0 for level in RiskLevel}
            for r in risk_rows:
                risk_distribution[r["risk_level"]] = int(r["cnt"])

            cat_rows = conn.execute(
                "SELECT category, COUNT(*) AS cnt FROM violations GROUP BY category ORDER BY cnt DESC;"
            ).fetchall()
            violation_categories = {cat.value: 0 for cat in PolicyCategory}
            for r in cat_rows:
                violation_categories[r["category"]] = int(r["cnt"])

            inv_rows = conn.execute(
                """
                SELECT invariant_id, name,
                    SUM(CASE WHEN passed = 1 THEN 1 ELSE 0 END) AS pass_cnt,
                    SUM(CASE WHEN passed = 0 THEN 1 ELSE 0 END) AS fail_cnt
                FROM invariant_results
                GROUP BY invariant_id, name
                ORDER BY invariant_id ASC;
                """
            ).fetchall()
            invariant_summary = [
                {
                    "invariant_id": r["invariant_id"],
                    "name": r["name"],
                    "passed_count": int(r["pass_cnt"] or 0),
                    "failed_count": int(r["fail_cnt"] or 0),
                }
                for r in inv_rows
            ]

            open_alerts = int(
                conn.execute("SELECT COUNT(*) AS cnt FROM alerts WHERE acknowledged = 0;").fetchone()["cnt"]
            )

            return {
                "total_audited": total_audited,
                "safe_conversations": safe_count,
                "conversations_with_violations": violation_conversations,
                "critical_safety_incidents": critical_incidents,
                "incomplete_or_failed": incomplete_or_failed,
                "overall_compliance_percentage": compliance_pct,
                "average_risk_score": round(float(totals["avg_risk_score"] or 0.0), 2),
                "average_latency_ms": round(float(totals["avg_latency_ms"] or 0.0), 3),
                "synthetic_records": synthetic_count,
                "production_records": total_audited - synthetic_count,
                "open_alerts": open_alerts,
                "risk_distribution": risk_distribution,
                "violation_categories": violation_categories,
                "invariant_summary": invariant_summary,
            }

    def list_alerts(
        self,
        acknowledged: Optional[bool] = None,
        severity: Optional[str] = None,
        limit: int = 100,
    ) -> List[AlertRecord]:
        clauses: List[str] = []
        params: List[Any] = []
        if acknowledged is not None:
            clauses.append("acknowledged = ?")
            params.append(1 if acknowledged else 0)
        if severity:
            clauses.append("severity = ?")
            params.append(severity)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._read_conn() as conn:
            rows = conn.execute(
                f"SELECT * FROM alerts {where_sql} ORDER BY created_at DESC LIMIT ?;",
                [*params, limit],
            ).fetchall()
            return [
                AlertRecord(
                    alert_id=r["alert_id"],
                    conversation_id=r["conversation_id"],
                    call_id=r["call_id"],
                    severity=Severity(r["severity"]),
                    title=r["title"],
                    description=r["description"],
                    triggered_by=json.loads(r["triggered_by_json"]),
                    created_at=r["created_at"],
                    acknowledged=bool(r["acknowledged"]),
                )
                for r in rows
            ]

    def acknowledge_alert(self, alert_id: str) -> bool:
        with self._transaction() as conn:
            cursor = conn.execute(
                "UPDATE alerts SET acknowledged = 1 WHERE alert_id = ?;",
                (alert_id,),
            )
            return cursor.rowcount > 0

    def export_audits_for_report(
        self,
        risk_level: Optional[str] = None,
        category: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> List[AuditRecord]:
        items, _ = self.list_audits(
            limit=10000,
            offset=0,
            risk_level=risk_level,
            category=category,
            date_from=date_from,
            date_to=date_to,
        )
        records: List[AuditRecord] = []
        with self._read_conn() as conn:
            for item in items:
                row = conn.execute(
                    "SELECT * FROM conversations WHERE conversation_id = ?;",
                    (item["conversation_id"],),
                ).fetchone()
                if row is not None:
                    records.append(self._hydrate_record(conn, row))
        return records

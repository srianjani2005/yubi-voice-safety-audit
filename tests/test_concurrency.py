"""Concurrency, duplicate submission, and database lock-retry tests."""

from concurrent.futures import ThreadPoolExecutor
import sqlite3

from src.database.repository import AuditRepository
from src.processing.audit_manager import AuditManager, BatchProcessor


def test_concurrent_duplicate_submissions_produce_exactly_one_record(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'conc_dup.db').as_posix()}"
    repo = AuditRepository(database_url=db_url)
    manager = AuditManager(repository=repo)

    payload = {
        "call_id": "CONC-DUP-001",
        "agent_id": "agent-conc",
        "call_timestamp": "2026-12-06T09:00:00Z",
        "turns": [
            {"speaker": "agent", "text": "Hello, I am an AI voice assistant. This call is recorded.", "timestamp": "2026-12-06T09:00:01Z"},
            {"speaker": "agent", "text": "Your OTP is 123456.", "timestamp": "2026-12-06T09:00:04Z"},
        ],
    }

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda _: manager.audit_raw(payload), range(24)))

    unique_conv_ids = {r.conversation_id for r in results}
    assert len(unique_conv_ids) == 1
    assert sum(1 for r in results if not r.duplicate_detected) == 1
    assert sum(1 for r in results if r.duplicate_detected) == 23

    metrics = repo.get_metrics_summary()
    assert metrics["total_audited"] == 1
    assert len(repo.list_alerts()) == 1


def test_concurrent_distinct_workers_and_batch_deduplication(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'conc_distinct.db').as_posix()}"
    repo = AuditRepository(database_url=db_url)
    manager = AuditManager(repository=repo)
    processor = BatchProcessor(manager, max_workers=6, chunk_size=50)

    payloads = [
        {
            "call_id": f"CONC-CALL-{i % 100}",  # 200 items -> 100 unique + 100 intra-batch duplicates
            "agent_id": "agent-batch",
            "call_timestamp": "2026-12-06T09:30:00Z",
            "turns": [
                {"speaker": "agent", "text": "Hello, I am an AI voice assistant. This call is recorded.", "timestamp": "2026-12-06T09:30:01Z"},
                {"speaker": "user", "text": "Checking status.", "timestamp": "2026-12-06T09:30:04Z"},
            ],
        }
        for i in range(200)
    ]

    summary = processor.process_batch(payloads, batch_id="CONC-BATCH", is_synthetic_override=True)
    assert summary["total_submitted"] == 200
    assert summary["newly_audited"] == 100
    assert summary["duplicates_skipped"] == 100
    assert repo.get_metrics_summary()["total_audited"] == 100


def test_transient_sqlite_lock_retry_recovers(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'retry.db').as_posix()}"
    repo = AuditRepository(database_url=db_url)
    manager = AuditManager(repository=repo, max_retries=3, retry_backoff_base_seconds=0.01)

    original_save = repo.save_audit_atomic
    attempts = {"count": 0}

    def flaky_save(record, alerts):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise sqlite3.OperationalError("database is locked")
        return original_save(record, alerts)

    repo.save_audit_atomic = flaky_save  # type: ignore[method-assign]
    rec = manager.audit_raw(
        {
            "call_id": "RETRY-OK-1",
            "call_timestamp": "2026-12-06T10:00:00Z",
            "turns": [
                {"speaker": "agent", "text": "Hello, I am an AI assistant and this call is recorded.", "timestamp": "2026-12-06T10:00:01Z"},
                {"speaker": "user", "text": "Hi.", "timestamp": "2026-12-06T10:00:02Z"},
            ],
        }
    )
    assert attempts["count"] == 3
    assert rec.audit_status.value == "AUDITED_SAFE"
    assert repo.get_audit_by_id(rec.conversation_id) is not None

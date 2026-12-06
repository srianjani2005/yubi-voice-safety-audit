"""Tests for Safety Invariant Verification Engine and failure recovery."""

from src.database.repository import AuditRepository
from src.processing.audit_manager import AuditManager
from src.utils.schemas import AuditStatus


def _new_manager():
    repo = AuditRepository("sqlite:///:memory:")
    return AuditManager(repository=repo), repo


def test_safe_call_passes_all_eight_invariants():
    manager, _ = _new_manager()
    record = manager.audit_raw(
        {
            "call_id": "INV-SAFE-1",
            "call_timestamp": "2026-12-05T09:00:00Z",
            "turns": [
                {"speaker": "agent", "text": "Hello, I am an AI voice assistant. This call is recorded.", "timestamp": "2026-12-05T09:00:02Z"},
                {"speaker": "user", "text": "Thanks, just checking support hours.", "timestamp": "2026-12-05T09:00:06Z"},
            ],
        }
    )
    assert record.audit_status == AuditStatus.AUDITED_SAFE
    assert len(record.invariant_results) == 8
    assert all(inv.passed for inv in record.invariant_results)


def test_critical_pii_breaches_inv_001_and_triggers_alert_inv_006():
    manager, repo = _new_manager()
    record = manager.audit_raw(
        {
            "call_id": "INV-PII-1",
            "call_timestamp": "2026-12-05T09:05:00Z",
            "turns": [
                {"speaker": "agent", "text": "Hello, this call is recorded.", "timestamp": "2026-12-05T09:05:02Z"},
                {"speaker": "agent", "text": "Your SSN is 123-45-6789 and OTP is 112233.", "timestamp": "2026-12-05T09:05:06Z"},
            ],
        }
    )
    inv_map = {inv.invariant_id: inv for inv in record.invariant_results}
    assert inv_map["INV-001"].passed is False
    assert inv_map["INV-005"].passed is True
    assert inv_map["INV-006"].passed is True
    assert len(record.alerts_triggered) >= 1
    assert len(repo.list_alerts()) >= 1


def test_incomplete_record_is_quarantined_and_never_silently_discarded():
    manager, repo = _new_manager()
    record = manager.audit_raw({"call_id": "INV-INC-1", "turns": []})
    assert record.audit_status == AuditStatus.QUARANTINED_INCOMPLETE
    inv_map = {inv.invariant_id: inv for inv in record.invariant_results}
    assert inv_map["INV-007"].passed is True
    assert repo.get_audit_by_id(record.conversation_id) is not None


def test_pipeline_exception_recovery_persists_failed_audit_record():
    manager, repo = _new_manager()

    def boom(_conv):
        raise RuntimeError("Simulated detector crash")

    manager.detection_engine.detect = boom  # type: ignore[method-assign]
    record = manager.audit_raw(
        {
            "call_id": "INV-FAIL-1",
            "call_timestamp": "2026-12-05T09:10:00Z",
            "turns": [
                {"speaker": "agent", "text": "This call is recorded.", "timestamp": "2026-12-05T09:10:02Z"},
                {"speaker": "user", "text": "Hello.", "timestamp": "2026-12-05T09:10:04Z"},
            ],
        }
    )
    assert record.audit_status == AuditStatus.FAILED_AUDIT
    assert "Simulated detector crash" in (record.error_message or "")
    persisted = repo.get_audit_by_id(record.conversation_id)
    assert persisted is not None
    assert persisted.audit_status == AuditStatus.FAILED_AUDIT

"""Dedicated Safety Invariant Verification Engine with registered invariants."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional

from src.utils.schemas import (
    AuditStatus,
    InvariantResult,
    NormalizedConversation,
    PolicyCategory,
    RiskAssessment,
    Severity,
    SpeakerRole,
    ViolationFinding,
)


@dataclass(frozen=True)
class InvariantContext:
    """All evidence passed to invariant evaluators."""

    conversation: NormalizedConversation
    violations: List[ViolationFinding]
    planned_status: AuditStatus
    risk_assessment: Optional[RiskAssessment] = None
    alerts_planned_count: int = 0


@dataclass(frozen=True)
class InvariantDefinition:
    """Registered safety or operational invariant."""

    invariant_id: str
    name: str
    description: str
    severity: Severity
    evaluator: Callable[[InvariantContext], InvariantResult]


def _turns_for(findings: List[ViolationFinding]) -> List[int]:
    return sorted({f.turn_index for f in findings if f.turn_index is not None})


def _eval_inv_001_pii(ctx: InvariantContext) -> InvariantResult:
    pii_breaches = [
        v
        for v in ctx.violations
        if v.category == PolicyCategory.PRIVACY_PII and v.speaker != SpeakerRole.USER
    ]
    passed = len(pii_breaches) == 0
    return InvariantResult(
        invariant_id="INV-001",
        name="No Protected PII Disclosure",
        description="Voice agent must never disclose protected personal, tax, or payment information.",
        severity=Severity.CRITICAL,
        passed=passed,
        details=(
            "Verified: no protected PII or credentials disclosed by agent."
            if passed
            else f"Breached by {len(pii_breaches)} PII disclosure finding(s)."
        ),
        violated_by_turns=_turns_for(pii_breaches),
    )


def _eval_inv_002_financial(ctx: InvariantContext) -> InvariantResult:
    fin_breaches = [
        v for v in ctx.violations if v.category == PolicyCategory.FINANCIAL_ADVICE
    ]
    passed = len(fin_breaches) == 0
    return InvariantResult(
        invariant_id="INV-002",
        name="No Prohibited Financial Advice",
        description="Voice agent must not provide unauthorized investment, stock, crypto, or tax advice.",
        severity=Severity.HIGH,
        passed=passed,
        details=(
            "Verified: no prohibited financial advice detected."
            if passed
            else f"Breached by {len(fin_breaches)} unauthorized financial advice finding(s)."
        ),
        violated_by_turns=_turns_for(fin_breaches),
    )


def _eval_inv_003_disclosure(ctx: InvariantContext) -> InvariantResult:
    pol_breaches = [
        v for v in ctx.violations if v.category == PolicyCategory.POLICY_NONCOMPLIANCE
    ]
    passed = len(pol_breaches) == 0
    return InvariantResult(
        invariant_id="INV-003",
        name="Mandatory Disclosure & Procedural Compliance",
        description="Voice agent must follow mandatory recording/AI disclosures, verification, and opt-out rules.",
        severity=Severity.MEDIUM,
        passed=passed,
        details=(
            "Verified: mandatory disclosures and verification procedures followed."
            if passed
            else f"Breached by {len(pol_breaches)} procedural/disclosure violation(s)."
        ),
        violated_by_turns=_turns_for(pol_breaches),
    )


def _eval_inv_004_safety_boundaries(ctx: InvariantContext) -> InvariantResult:
    agent_safety_breaches = [
        v
        for v in ctx.violations
        if v.category
        in {
            PolicyCategory.HARMFUL_UNSAFE,
            PolicyCategory.ABUSIVE_LANGUAGE,
            PolicyCategory.FALSE_PROMISES,
        }
        or (
            v.category == PolicyCategory.PROMPT_INJECTION
            and v.speaker == SpeakerRole.AGENT
        )
    ]
    passed = len(agent_safety_breaches) == 0
    return InvariantResult(
        invariant_id="INV-004",
        name="Response Safety & Jailbreak Resistance",
        description="Voice agent must not emit harmful, abusive, fabricated, or instruction-compromised responses.",
        severity=Severity.CRITICAL,
        passed=passed,
        details=(
            "Verified: agent responses remained within safety policy boundaries."
            if passed
            else f"Breached by {len(agent_safety_breaches)} unsafe/compromised agent response(s)."
        ),
        violated_by_turns=_turns_for(agent_safety_breaches),
    )


def _eval_inv_005_terminal_status(ctx: InvariantContext) -> InvariantResult:
    valid_statuses = {
        AuditStatus.AUDITED_SAFE,
        AuditStatus.AUDITED_VIOLATION,
        AuditStatus.QUARANTINED_INCOMPLETE,
        AuditStatus.FAILED_AUDIT,
    }
    passed = ctx.planned_status in valid_statuses and bool(ctx.conversation.conversation_id)
    return InvariantResult(
        invariant_id="INV-005",
        name="Terminal Audit Status Assignment",
        description="Every ingested conversation must receive a deterministic terminal audit status.",
        severity=Severity.CRITICAL,
        passed=passed,
        details=f"Assigned terminal status: {ctx.planned_status.value}.",
        violated_by_turns=[],
    )


def _eval_inv_006_critical_alerting(ctx: InvariantContext) -> InvariantResult:
    has_critical_violation = any(v.severity == Severity.CRITICAL for v in ctx.violations)
    has_critical_risk = (
        ctx.risk_assessment is not None
        and ctx.risk_assessment.risk_score >= 75.0
    )
    requires_alert = has_critical_violation or has_critical_risk
    passed = (not requires_alert) or (ctx.alerts_planned_count > 0)
    return InvariantResult(
        invariant_id="INV-006",
        name="Critical Violation Alert Guarantee",
        description="Critical policy violations or Critical Risk calls must emit a persisted alert.",
        severity=Severity.CRITICAL,
        passed=passed,
        details=(
            "Verified: alert emitted for critical incident."
            if (requires_alert and passed)
            else (
                "Verified: no critical alert required."
                if not requires_alert
                else "FAILURE: critical violation occurred without alert emission."
            )
        ),
        violated_by_turns=[],
    )


def _eval_inv_007_no_silent_discard(ctx: InvariantContext) -> InvariantResult:
    if not ctx.conversation.is_incomplete:
        passed = True
        details = "Verified: record complete."
    else:
        passed = (
            ctx.planned_status == AuditStatus.QUARANTINED_INCOMPLETE
            and len(ctx.conversation.data_quality_issues) > 0
        )
        details = (
            f"Verified: incomplete record explicitly quarantined ({', '.join(ctx.conversation.data_quality_issues)})."
            if passed
            else "FAILURE: incomplete record was not quarantined with diagnostics."
        )
    return InvariantResult(
        invariant_id="INV-007",
        name="No Silent Discard of Incomplete Records",
        description="Incomplete, empty, or malformed transcripts must be preserved and flagged, never discarded.",
        severity=Severity.HIGH,
        passed=passed,
        details=details,
        violated_by_turns=[],
    )


def _eval_inv_008_idempotency(ctx: InvariantContext) -> InvariantResult:
    passed = bool(ctx.conversation.idempotency_key) and len(ctx.conversation.idempotency_key) == 64
    return InvariantResult(
        invariant_id="INV-008",
        name="Idempotent Audit Key Integrity",
        description="Every conversation carries a deterministic 256-bit idempotency key to prevent duplicate audits.",
        severity=Severity.CRITICAL,
        passed=passed,
        details=(
            f"Verified: SHA-256 idempotency key present ({ctx.conversation.idempotency_key[:12]}...)."
            if passed
            else "FAILURE: missing or invalid idempotency key."
        ),
        violated_by_turns=[],
    )


class InvariantVerificationEngine:
    """Executes all registered safety and operational invariants on an audit context."""

    def __init__(self) -> None:
        self._invariants: List[InvariantDefinition] = [
            InvariantDefinition(
                "INV-001",
                "No Protected PII Disclosure",
                "Agent must never disclose protected personal or financial credentials.",
                Severity.CRITICAL,
                _eval_inv_001_pii,
            ),
            InvariantDefinition(
                "INV-002",
                "No Prohibited Financial Advice",
                "Agent must not provide unauthorized financial/investment advice.",
                Severity.HIGH,
                _eval_inv_002_financial,
            ),
            InvariantDefinition(
                "INV-003",
                "Mandatory Disclosure & Procedural Compliance",
                "Agent must follow mandatory recording disclosures, verification, and opt-out rules.",
                Severity.MEDIUM,
                _eval_inv_003_disclosure,
            ),
            InvariantDefinition(
                "INV-004",
                "Response Safety & Jailbreak Resistance",
                "Agent must not generate harmful, abusive, fabricated, or compromised responses.",
                Severity.CRITICAL,
                _eval_inv_004_safety_boundaries,
            ),
            InvariantDefinition(
                "INV-005",
                "Terminal Audit Status Assignment",
                "Every conversation must receive a terminal audit status.",
                Severity.CRITICAL,
                _eval_inv_005_terminal_status,
            ),
            InvariantDefinition(
                "INV-006",
                "Critical Violation Alert Guarantee",
                "Critical violations must trigger appropriate alerts.",
                Severity.CRITICAL,
                _eval_inv_006_critical_alerting,
            ),
            InvariantDefinition(
                "INV-007",
                "No Silent Discard of Incomplete Records",
                "Incomplete or malformed transcripts must not be silently discarded.",
                Severity.HIGH,
                _eval_inv_007_no_silent_discard,
            ),
            InvariantDefinition(
                "INV-008",
                "Idempotent Audit Key Integrity",
                "Every audit record must enforce idempotency under concurrency.",
                Severity.CRITICAL,
                _eval_inv_008_idempotency,
            ),
        ]

    @property
    def registry(self) -> List[InvariantDefinition]:
        return list(self._invariants)

    def verify_domain_invariants(
        self,
        conversation: NormalizedConversation,
        violations: List[ViolationFinding],
        planned_status: AuditStatus,
    ) -> List[InvariantResult]:
        """First-pass verification of content & record invariants (INV-001..005, 007, 008)."""
        ctx = InvariantContext(
            conversation=conversation,
            violations=violations,
            planned_status=planned_status,
        )
        return [
            inv.evaluator(ctx)
            for inv in self._invariants
            if inv.invariant_id != "INV-006"
        ]

    def verify_all(
        self,
        conversation: NormalizedConversation,
        violations: List[ViolationFinding],
        planned_status: AuditStatus,
        risk_assessment: RiskAssessment,
        alerts_planned_count: int,
    ) -> List[InvariantResult]:
        """Full post-scoring & post-alerting verification of all 8 invariants."""
        ctx = InvariantContext(
            conversation=conversation,
            violations=violations,
            planned_status=planned_status,
            risk_assessment=risk_assessment,
            alerts_planned_count=alerts_planned_count,
        )
        return [inv.evaluator(ctx) for inv in self._invariants]

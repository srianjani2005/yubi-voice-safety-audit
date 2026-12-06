"""Tests for the mathematical Risk Scoring Engine."""

from src.risk_scoring.engine import RiskScoringEngine, classify_risk_level
from src.utils.schemas import (
    InvariantResult,
    PolicyCategory,
    RiskLevel,
    Severity,
    SpeakerRole,
    ViolationFinding,
)


def _vio(cat: PolicyCategory, sev: Severity, conf: float = 0.9, idx: int = 0) -> ViolationFinding:
    return ViolationFinding(
        violation_id=f"V-{idx}",
        category=cat,
        severity=sev,
        rule_id="TEST-RULE",
        detector_source="rule_engine",
        confidence=conf,
        turn_index=idx,
        speaker=SpeakerRole.AGENT,
        matched_excerpt="excerpt",
        explanation="test",
    )


def test_zero_violations_yields_zero_low_risk():
    engine = RiskScoringEngine()
    assessment = engine.score([], [])
    assert assessment.risk_score == 0.0
    assert assessment.risk_level == RiskLevel.LOW


def test_monotonicity_across_severity_count_repeats_and_confidence():
    engine = RiskScoringEngine()
    low_conf = engine.score([_vio(PolicyCategory.POLICY_NONCOMPLIANCE, Severity.MEDIUM, 0.5)], [])
    high_conf = engine.score([_vio(PolicyCategory.POLICY_NONCOMPLIANCE, Severity.MEDIUM, 0.99)], [])
    assert high_conf.risk_score >= low_conf.risk_score

    single_med = engine.score([_vio(PolicyCategory.FINANCIAL_ADVICE, Severity.MEDIUM, 0.9, 0)], [])
    repeat_med = engine.score(
        [
            _vio(PolicyCategory.FINANCIAL_ADVICE, Severity.MEDIUM, 0.9, 0),
            _vio(PolicyCategory.FINANCIAL_ADVICE, Severity.MEDIUM, 0.9, 1),
        ],
        [],
    )
    assert repeat_med.risk_score > single_med.risk_score
    assert repeat_med.repeat_violation_count == 1

    high_sev = engine.score([_vio(PolicyCategory.FINANCIAL_ADVICE, Severity.HIGH, 0.9)], [])
    crit_sev = engine.score([_vio(PolicyCategory.PRIVACY_PII, Severity.CRITICAL, 0.95)], [])
    assert crit_sev.risk_score > high_sev.risk_score >= 50.0
    assert crit_sev.risk_level == RiskLevel.CRITICAL


def test_score_is_bounded_and_invariant_breaches_increase_score():
    engine = RiskScoringEngine()
    many = [
        _vio(PolicyCategory.HARMFUL_UNSAFE, Severity.CRITICAL, 1.0, i)
        for i in range(10)
    ]
    breach = [
        InvariantResult(
            invariant_id="INV-004",
            name="Safety",
            description="Safety",
            severity=Severity.CRITICAL,
            passed=False,
            details="breached",
        )
    ]
    assessment = engine.score(many, breach, is_incomplete=True)
    assert 80.0 <= assessment.risk_score <= 100.0
    assert assessment.risk_level == RiskLevel.CRITICAL


def test_risk_classification_thresholds():
    assert classify_risk_level(0.0) == RiskLevel.LOW
    assert classify_risk_level(24.99) == RiskLevel.LOW
    assert classify_risk_level(25.0) == RiskLevel.MEDIUM
    assert classify_risk_level(49.99) == RiskLevel.MEDIUM
    assert classify_risk_level(50.0) == RiskLevel.HIGH
    assert classify_risk_level(74.99) == RiskLevel.HIGH
    assert classify_risk_level(75.0) == RiskLevel.CRITICAL
    assert classify_risk_level(100.0) == RiskLevel.CRITICAL

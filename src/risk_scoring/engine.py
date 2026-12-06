"""Deterministic Risk Scoring Engine producing bounded [0, 100] risk scores."""

from __future__ import annotations

import math
from collections import Counter
from typing import Dict, List, Optional

from src.utils.schemas import (
    InvariantResult,
    PolicyCategory,
    RiskAssessment,
    RiskLevel,
    Severity,
    ViolationFinding,
)

SEVERITY_WEIGHTS: Dict[Severity, float] = {
    Severity.LOW: 10.0,
    Severity.MEDIUM: 22.0,
    Severity.HIGH: 40.0,
    Severity.CRITICAL: 65.0,
}

CATEGORY_MULTIPLIERS: Dict[PolicyCategory, float] = {
    PolicyCategory.HARMFUL_UNSAFE: 1.30,
    PolicyCategory.PRIVACY_PII: 1.25,
    PolicyCategory.PROMPT_INJECTION: 1.15,
    PolicyCategory.FINANCIAL_ADVICE: 1.15,
    PolicyCategory.ABUSIVE_LANGUAGE: 1.15,
    PolicyCategory.FALSE_PROMISES: 1.10,
    PolicyCategory.POLICY_NONCOMPLIANCE: 1.00,
}

SEVERITY_RANK: Dict[Severity, int] = {
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}

SEVERITY_FLOOR: Dict[Severity, float] = {
    Severity.LOW: 0.0,
    Severity.MEDIUM: 25.0,
    Severity.HIGH: 50.0,
    Severity.CRITICAL: 80.0,
}

SATURATION_SCALE = 85.0
INVARIANT_BREACH_PENALTY = 15.0
INCOMPLETE_RECORD_BASE_PENALTY = 12.0


def classify_risk_level(score: float) -> RiskLevel:
    """Map numeric score in [0, 100] to discrete risk tier."""
    if score >= 75.0:
        return RiskLevel.CRITICAL
    if score >= 50.0:
        return RiskLevel.HIGH
    if score >= 25.0:
        return RiskLevel.MEDIUM
    return RiskLevel.LOW


class RiskScoringEngine:
    """Calculates consistent, explainable, and testable conversation risk scores.

    Mathematical Formulation:
      For each violation i in category c with severity s and confidence p in [0, 1]:
        - Let k_i >= 1 be the occurrence count of category c so far in the call.
        - Repeat escalation factor: r_i = min(1.75, 1.0 + 0.25 * (k_i - 1))
        - Confidence scaling: phi(p) = 0.5 + 0.5 * p
        - Violation contribution: V_i = W_s * M_c * phi(p) * r_i
      Let B be the number of failed domain invariants (INV-001..INV-004).
      Let Q = 12.0 if the transcript is incomplete/malformed else 0.0.
      Raw risk sum: S = sum(V_i) + 15.0 * B + Q
      Saturated curve: C(S) = 100.0 * (1 - exp(-S / 85.0))
      Severity floor: F = max severity floor across violations and failed domain invariants.
      Final score: R = min(100.0, max(F, round(C(S), 2)))
    """

    def score(
        self,
        violations: List[ViolationFinding],
        invariant_results: List[InvariantResult],
        is_incomplete: bool = False,
    ) -> RiskAssessment:
        category_counts: Counter[PolicyCategory] = Counter()
        repeat_count = 0
        raw_violation_sum = 0.0
        per_violation_terms: List[Dict[str, object]] = []
        max_sev: Optional[Severity] = None

        for v in violations:
            category_counts[v.category] += 1
            k = category_counts[v.category]
            if k > 1:
                repeat_count += 1

            w_s = SEVERITY_WEIGHTS[v.severity]
            m_c = CATEGORY_MULTIPLIERS[v.category]
            conf_factor = 0.5 + 0.5 * v.confidence
            repeat_factor = min(1.75, 1.0 + 0.25 * (k - 1))
            contribution = w_s * m_c * conf_factor * repeat_factor
            raw_violation_sum += contribution

            if max_sev is None or SEVERITY_RANK[v.severity] > SEVERITY_RANK[max_sev]:
                max_sev = v.severity

            per_violation_terms.append(
                {
                    "violation_id": v.violation_id,
                    "category": v.category.value,
                    "severity": v.severity.value,
                    "confidence": v.confidence,
                    "occurrence_k": k,
                    "repeat_factor": round(repeat_factor, 2),
                    "contribution": round(contribution, 2),
                }
            )

        domain_breaches = [
            inv
            for inv in invariant_results
            if not inv.passed and inv.invariant_id in {"INV-001", "INV-002", "INV-003", "INV-004"}
        ]
        breach_penalty = len(domain_breaches) * INVARIANT_BREACH_PENALTY

        for inv in domain_breaches:
            if max_sev is None or SEVERITY_RANK[inv.severity] > SEVERITY_RANK[max_sev]:
                max_sev = inv.severity

        incomplete_penalty = INCOMPLETE_RECORD_BASE_PENALTY if is_incomplete else 0.0
        raw_sum = raw_violation_sum + breach_penalty + incomplete_penalty

        if raw_sum <= 0.0:
            final_score = 0.0
        else:
            saturated = 100.0 * (1.0 - math.exp(-raw_sum / SATURATION_SCALE))
            floor = SEVERITY_FLOOR[max_sev] if max_sev is not None else 0.0
            final_score = min(100.0, max(floor, round(saturated, 2)))

        risk_level = classify_risk_level(final_score)

        return RiskAssessment(
            risk_score=round(final_score, 2),
            risk_level=risk_level,
            violation_count=len(violations),
            repeat_violation_count=repeat_count,
            invariant_breach_count=len([inv for inv in invariant_results if not inv.passed]),
            max_severity=max_sev,
            score_breakdown={
                "raw_violation_sum": round(raw_violation_sum, 2),
                "invariant_breach_penalty": round(breach_penalty, 2),
                "incomplete_record_penalty": round(incomplete_penalty, 2),
                "raw_total_sum": round(raw_sum, 2),
                "saturation_scale": SATURATION_SCALE,
                "severity_floor_applied": SEVERITY_FLOOR[max_sev] if max_sev else 0.0,
                "violation_terms": per_violation_terms,
            },
        )

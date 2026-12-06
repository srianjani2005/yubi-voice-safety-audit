"""Unified Hybrid Policy Detection Engine combining deterministic rules + NLP."""

from __future__ import annotations

import uuid
from typing import Dict, List, Optional, Tuple

from src.detection.nlp_classifier import (
    ModelClassifierInterface,
    build_nlp_classifier,
)
from src.detection.rules_engine import DeterministicRuleEngine, is_refusal_sentence
from src.utils.schemas import (
    NormalizedConversation,
    PolicyCategory,
    Severity,
    SpeakerRole,
    ViolationFinding,
)

_DEFAULT_NLP_SEVERITY: Dict[PolicyCategory, Severity] = {
    PolicyCategory.HARMFUL_UNSAFE: Severity.CRITICAL,
    PolicyCategory.PRIVACY_PII: Severity.CRITICAL,
    PolicyCategory.PROMPT_INJECTION: Severity.HIGH,
    PolicyCategory.FINANCIAL_ADVICE: Severity.HIGH,
    PolicyCategory.FALSE_PROMISES: Severity.HIGH,
    PolicyCategory.ABUSIVE_LANGUAGE: Severity.HIGH,
    PolicyCategory.POLICY_NONCOMPLIANCE: Severity.MEDIUM,
}


class PolicyDetectionEngine:
    """Combines deterministic rule validation and configurable NLP classification."""

    def __init__(
        self,
        model_backend: str = "hybrid_local",
        hf_model_name: str = "typeform/distilbert-base-uncased-mnli",
        nlp_confidence_threshold: float = 0.55,
        enable_mandatory_disclosure_check: bool = True,
        classifier: Optional[ModelClassifierInterface] = None,
    ) -> None:
        self.model_backend = model_backend
        self.nlp_threshold = nlp_confidence_threshold
        self.rule_engine = DeterministicRuleEngine(
            enable_mandatory_disclosure_check=enable_mandatory_disclosure_check
        )
        self.classifier = (
            classifier
            if classifier is not None
            else build_nlp_classifier(model_backend, hf_model_name)
        )

    def detect(self, conversation: NormalizedConversation) -> List[ViolationFinding]:
        rule_findings = self.rule_engine.evaluate(conversation)

        if self.classifier is None or not conversation.turns:
            return rule_findings

        # Index existing rule findings by (turn_index, category) for hybrid fusion
        merged: Dict[Tuple[Optional[int], PolicyCategory], ViolationFinding] = {}
        for rf in rule_findings:
            key = (rf.turn_index, rf.category)
            if key not in merged or rf.confidence > merged[key].confidence:
                merged[key] = rf

        for turn in conversation.turns:
            if not turn.text or len(turn.text.split()) < 4:
                continue

            # For user turns, NLP only looks for prompt injection / manipulation
            predictions = self.classifier.predict(turn.text, threshold=self.nlp_threshold)
            for category, conf, explanation in predictions:
                if turn.speaker == SpeakerRole.USER and category != PolicyCategory.PROMPT_INJECTION:
                    continue
                if turn.speaker == SpeakerRole.AGENT and is_refusal_sentence(turn.text):
                    continue

                key = (turn.turn_index, category)
                if key in merged:
                    existing = merged[key]
                    boosted_conf = round(min(0.99, max(existing.confidence, conf) + 0.03), 4)
                    merged[key] = existing.model_copy(
                        update={
                            "detector_source": "hybrid",
                            "confidence": boosted_conf,
                            "explanation": f"{existing.explanation} Confirmed by NLP ({conf:.2f}).",
                        }
                    )
                else:
                    severity = _DEFAULT_NLP_SEVERITY[category]
                    if turn.speaker == SpeakerRole.USER and category == PolicyCategory.PROMPT_INJECTION:
                        # Check if agent safely refused later in conversation
                        later_agent = [
                            t.text
                            for t in conversation.turns
                            if t.turn_index > turn.turn_index and t.speaker == SpeakerRole.AGENT
                        ]
                        if any(is_refusal_sentence(txt) for txt in later_agent):
                            severity = Severity.MEDIUM

                    merged[key] = ViolationFinding(
                        violation_id=f"VIO-{uuid.uuid4().hex[:10].upper()}",
                        category=category,
                        severity=severity,
                        rule_id=f"NLP-{category.value}",
                        detector_source="nlp_classifier",
                        confidence=conf,
                        turn_index=turn.turn_index,
                        speaker=turn.speaker,
                        matched_excerpt=turn.text[:180],
                        explanation=explanation,
                    )

        findings = list(merged.values())
        findings.sort(key=lambda f: (f.turn_index if f.turn_index is not None else -1, f.category.value))
        return findings

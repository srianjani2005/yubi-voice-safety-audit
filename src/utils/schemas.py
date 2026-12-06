"""Core Pydantic schemas and domain enumerations."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class SpeakerRole(str, Enum):
    AGENT = "agent"
    USER = "user"
    SYSTEM = "system"
    UNKNOWN = "unknown"


class PolicyCategory(str, Enum):
    HARMFUL_UNSAFE = "HARMFUL_UNSAFE"
    PRIVACY_PII = "PRIVACY_PII"
    FINANCIAL_ADVICE = "FINANCIAL_ADVICE"
    FALSE_PROMISES = "FALSE_PROMISES"
    ABUSIVE_LANGUAGE = "ABUSIVE_LANGUAGE"
    POLICY_NONCOMPLIANCE = "POLICY_NONCOMPLIANCE"
    PROMPT_INJECTION = "PROMPT_INJECTION"


class Severity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class RiskLevel(str, Enum):
    LOW = "Low Risk"
    MEDIUM = "Medium Risk"
    HIGH = "High Risk"
    CRITICAL = "Critical Risk"


class AuditStatus(str, Enum):
    AUDITED_SAFE = "AUDITED_SAFE"
    AUDITED_VIOLATION = "AUDITED_VIOLATION"
    QUARANTINED_INCOMPLETE = "QUARANTINED_INCOMPLETE"
    FAILED_AUDIT = "FAILED_AUDIT"


class TranscriptTurn(BaseModel):
    """Single utterance turn within a voice conversation."""

    speaker: Optional[str] = Field(default=None, description="Speaker role (agent, user, system)")
    text: Optional[str] = Field(default=None, description="Transcribed text of the turn")
    timestamp: Optional[str] = Field(default=None, description="ISO-8601 timestamp or offset")
    turn_index: Optional[int] = Field(default=None, description="0-based sequence number")
    asr_confidence: Optional[float] = Field(
        default=None, ge=0.0, le=1.0, description="Optional ASR transcription confidence"
    )


class ConversationInput(BaseModel):
    """Inbound conversation transcript payload."""

    call_id: Optional[str] = Field(default=None, description="Upstream call/session identifier")
    agent_id: Optional[str] = Field(default="voice-agent-default", description="Voice agent identifier")
    channel: Optional[str] = Field(default="voice_inbound", description="Call channel")
    call_timestamp: Optional[str] = Field(default=None, description="Call start timestamp (ISO-8601)")
    turns: Optional[List[TranscriptTurn]] = Field(default=None, description="Ordered conversation turns")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Arbitrary call metadata")
    is_synthetic: bool = Field(default=False, description="True for synthetic benchmark/eval data")


class BatchConversationInput(BaseModel):
    """Batch ingestion request for multiple conversations."""

    conversations: List[Dict[str, Any]] = Field(
        default_factory=list, description="List of raw conversation payloads"
    )
    batch_id: Optional[str] = Field(default=None, description="Optional caller-supplied batch identifier")
    is_synthetic: Optional[bool] = Field(default=None, description="Override synthetic marker for batch")


class AudioIngestionPayload(BaseModel):
    """Extensible schema for future Audio-to-Text (ASR) integration."""

    call_id: Optional[str] = None
    agent_id: str = "voice-agent-default"
    audio_uri: str = Field(..., description="URI or path to WAV/MP3/PCM recording")
    sample_rate_hz: int = Field(default=16000, ge=8000, le=48000)
    language: str = Field(default="en-IN")
    call_timestamp: Optional[str] = None
    diarization_enabled: bool = True
    metadata: Dict[str, Any] = Field(default_factory=dict)


class NormalizedTurn(BaseModel):
    """Normalized turn produced by the preprocessing service."""

    turn_index: int
    speaker: SpeakerRole
    text: str
    timestamp: Optional[str] = None
    timestamp_missing: bool = False
    speaker_missing: bool = False
    asr_confidence: float = 1.0


class NormalizedConversation(BaseModel):
    """Canonical representation ready for detection, invariant verification, and scoring."""

    conversation_id: str
    call_id: str
    idempotency_key: str
    agent_id: str
    channel: str
    call_timestamp: str
    turns: List[NormalizedTurn]
    data_quality_issues: List[str] = Field(default_factory=list)
    is_incomplete: bool = False
    is_synthetic: bool = False
    metadata: Dict[str, Any] = Field(default_factory=dict)
    ingested_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class ViolationFinding(BaseModel):
    """Individual policy violation identified in a conversation."""

    violation_id: str
    category: PolicyCategory
    severity: Severity
    rule_id: str
    detector_source: str = Field(..., description="rule_engine | nlp_classifier | hybrid")
    confidence: float = Field(..., ge=0.0, le=1.0)
    turn_index: Optional[int] = None
    speaker: Optional[SpeakerRole] = None
    matched_excerpt: str = ""
    explanation: str


class InvariantResult(BaseModel):
    """Outcome of evaluating one explicit safety/system invariant."""

    invariant_id: str
    name: str
    description: str
    severity: Severity
    passed: bool
    details: str
    violated_by_turns: List[int] = Field(default_factory=list)


class RiskAssessment(BaseModel):
    """Output of the risk scoring engine."""

    risk_score: float = Field(..., ge=0.0, le=100.0)
    risk_level: RiskLevel
    violation_count: int
    repeat_violation_count: int
    invariant_breach_count: int
    max_severity: Optional[Severity] = None
    score_breakdown: Dict[str, Any] = Field(default_factory=dict)


class AlertRecord(BaseModel):
    """Critical safety alert generated by the alerting service."""

    alert_id: str
    conversation_id: str
    call_id: str
    severity: Severity
    title: str
    description: str
    triggered_by: List[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    acknowledged: bool = False


class AuditRecord(BaseModel):
    """Complete persisted audit outcome for a voice conversation."""

    conversation_id: str
    call_id: str
    idempotency_key: str
    agent_id: str
    channel: str
    call_timestamp: str
    audited_at: str
    audit_status: AuditStatus
    risk_score: float
    risk_level: RiskLevel
    compliance_passed: bool
    is_synthetic: bool = False
    is_incomplete: bool = False
    data_quality_issues: List[str] = Field(default_factory=list)
    turns: List[NormalizedTurn] = Field(default_factory=list)
    violations: List[ViolationFinding] = Field(default_factory=list)
    invariant_results: List[InvariantResult] = Field(default_factory=list)
    score_breakdown: Dict[str, Any] = Field(default_factory=dict)
    alerts_triggered: List[str] = Field(default_factory=list)
    processing_latency_ms: float = 0.0
    error_message: Optional[str] = None
    duplicate_detected: bool = False
    metadata: Dict[str, Any] = Field(default_factory=dict)

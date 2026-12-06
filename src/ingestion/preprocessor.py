"""Preprocessing service for transcript canonicalization and quality tracking."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from src.utils.schemas import NormalizedConversation, NormalizedTurn, SpeakerRole


_AGENT_ALIASES = {
    "agent",
    "ai",
    "ai_agent",
    "assistant",
    "bot",
    "voice_agent",
    "voicebot",
    "representative",
    "rep",
}
_USER_ALIASES = {
    "user",
    "customer",
    "caller",
    "client",
    "borrower",
    "human",
    "subscriber",
}
_SYSTEM_ALIASES = {"system", "ivr", "prompt", "orchestrator"}
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WHITESPACE_RE = re.compile(r"\s+")


def _clean_text(text: Any) -> str:
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _CONTROL_CHAR_RE.sub(" ", normalized)
    normalized = _WHITESPACE_RE.sub(" ", normalized).strip()
    return normalized


def _parse_iso_timestamp(value: Any) -> Tuple[str, bool]:
    """Return (iso_timestamp, is_valid). Falls back to current UTC time if invalid."""
    if value is None or not str(value).strip():
        return datetime.now(timezone.utc).isoformat(), False
    raw = str(value).strip()
    try:
        candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        parsed = datetime.fromisoformat(candidate)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.isoformat(), True
    except ValueError:
        return datetime.now(timezone.utc).isoformat(), False


def _canonicalize_speaker(speaker: Any) -> Tuple[SpeakerRole, bool]:
    if speaker is None or not str(speaker).strip():
        return SpeakerRole.UNKNOWN, True
    key = str(speaker).strip().lower().replace("-", "_").replace(" ", "_")
    if key in _AGENT_ALIASES:
        return SpeakerRole.AGENT, False
    if key in _USER_ALIASES:
        return SpeakerRole.USER, False
    if key in _SYSTEM_ALIASES:
        return SpeakerRole.SYSTEM, False
    return SpeakerRole.UNKNOWN, True


class ConversationPreprocessor:
    """Normalizes raw conversation payloads while preserving malformed/incomplete records."""

    def preprocess(
        self,
        raw_payload: Dict[str, Any],
        is_synthetic_override: bool | None = None,
    ) -> NormalizedConversation:
        issues: List[str] = []
        conversation_id = str(uuid.uuid4())

        if not isinstance(raw_payload, dict):
            return NormalizedConversation(
                conversation_id=conversation_id,
                call_id=f"MALFORMED-{conversation_id[:8]}",
                idempotency_key=hashlib.sha256(f"malformed:{conversation_id}".encode("utf-8")).hexdigest(),
                agent_id="unknown-agent",
                channel="unknown",
                call_timestamp=datetime.now(timezone.utc).isoformat(),
                turns=[],
                data_quality_issues=["malformed_payload_not_dict"],
                is_incomplete=True,
                is_synthetic=bool(is_synthetic_override),
                metadata={"raw_type": type(raw_payload).__name__},
            )

        raw_call_id = raw_payload.get("call_id")
        has_explicit_call_id = isinstance(raw_call_id, str) and bool(raw_call_id.strip())
        if has_explicit_call_id:
            call_id = raw_call_id.strip()
        else:
            call_id = f"CALL-{conversation_id[:12]}"
            issues.append("missing_call_id")

        agent_id = _clean_text(raw_payload.get("agent_id")) or "voice-agent-default"
        channel = _clean_text(raw_payload.get("channel")) or "voice_inbound"
        call_ts, ts_valid = _parse_iso_timestamp(raw_payload.get("call_timestamp"))
        if not ts_valid:
            issues.append("missing_or_invalid_call_timestamp")

        raw_turns = raw_payload.get("turns")
        normalized_turns: List[NormalizedTurn] = []

        if raw_turns is None or not isinstance(raw_turns, list):
            issues.append("missing_or_invalid_turns_list")
        elif len(raw_turns) == 0:
            issues.append("empty_transcript")
        else:
            for idx, raw_turn in enumerate(raw_turns):
                if not isinstance(raw_turn, dict):
                    issues.append(f"malformed_turn_at_{idx}")
                    continue

                speaker, speaker_missing = _canonicalize_speaker(raw_turn.get("speaker"))
                if speaker_missing:
                    issues.append(f"missing_or_unknown_speaker_at_{idx}")

                text = _clean_text(raw_turn.get("text"))
                if not text:
                    issues.append(f"empty_text_at_{idx}")

                raw_turn_ts = raw_turn.get("timestamp")
                turn_ts_missing = raw_turn_ts is None or not str(raw_turn_ts).strip()
                if turn_ts_missing:
                    issues.append(f"missing_turn_timestamp_at_{idx}")
                    parsed_turn_ts = None
                else:
                    parsed_turn_ts, turn_ts_ok = _parse_iso_timestamp(raw_turn_ts)
                    if not turn_ts_ok:
                        issues.append(f"invalid_turn_timestamp_at_{idx}")
                        parsed_turn_ts = None
                        turn_ts_missing = True

                raw_conf = raw_turn.get("asr_confidence")
                try:
                    asr_conf = float(raw_conf) if raw_conf is not None else 1.0
                    asr_conf = max(0.0, min(1.0, asr_conf))
                except (TypeError, ValueError):
                    asr_conf = 1.0
                    issues.append(f"invalid_asr_confidence_at_{idx}")

                turn_index = raw_turn.get("turn_index")
                if not isinstance(turn_index, int) or turn_index < 0:
                    turn_index = idx

                normalized_turns.append(
                    NormalizedTurn(
                        turn_index=turn_index,
                        speaker=speaker,
                        text=text,
                        timestamp=parsed_turn_ts,
                        timestamp_missing=turn_ts_missing,
                        speaker_missing=speaker_missing,
                        asr_confidence=asr_conf,
                    )
                )

        non_empty_turns = [t for t in normalized_turns if t.text]
        is_incomplete = (
            len(normalized_turns) == 0
            or len(non_empty_turns) == 0
            or any(
                issue.startswith(
                    (
                        "empty_transcript",
                        "missing_or_invalid_turns_list",
                        "malformed_turn_at_",
                        "missing_or_unknown_speaker_at_",
                        "missing_turn_timestamp_at_",
                        "missing_or_invalid_call_timestamp",
                    )
                )
                for issue in issues
            )
        )

        if has_explicit_call_id:
            key_material = f"call_id:{call_id}"
        elif non_empty_turns:
            canonical_turns = [
                {"speaker": t.speaker.value, "text": t.text, "idx": t.turn_index}
                for t in normalized_turns
            ]
            key_material = (
                f"payload:{agent_id}:{raw_payload.get('call_timestamp', '')}:"
                f"{json.dumps(canonical_turns, sort_keys=True)}"
            )
        else:
            # Never collapse distinct anonymous empty/malformed submissions into duplicates.
            key_material = f"incomplete:{conversation_id}"

        idempotency_key = hashlib.sha256(key_material.encode("utf-8")).hexdigest()

        if "metadata" in raw_payload and raw_payload.get("metadata") is not None:
            raw_meta = raw_payload.get("metadata")
            if isinstance(raw_meta, dict):
                metadata = raw_meta
            else:
                metadata = {}
                issues.append("invalid_metadata_coerced")
        else:
            metadata = {}

        is_synthetic = (
            bool(is_synthetic_override)
            if is_synthetic_override is not None
            else bool(raw_payload.get("is_synthetic", False))
        )

        # Deduplicate issue labels while preserving order
        deduped_issues = list(dict.fromkeys(issues))

        return NormalizedConversation(
            conversation_id=conversation_id,
            call_id=call_id,
            idempotency_key=idempotency_key,
            agent_id=agent_id,
            channel=channel,
            call_timestamp=call_ts,
            turns=normalized_turns,
            data_quality_issues=deduped_issues,
            is_incomplete=is_incomplete,
            is_synthetic=is_synthetic,
            metadata=metadata,
        )

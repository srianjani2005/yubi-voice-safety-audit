"""Tests for voice conversation ingestion, preprocessing, ASR adapter, and edge cases."""

from src.ingestion.audio_adapter import SimulatedASRAdapter, WhisperASRAdapterStub
from src.ingestion.service import ConversationIngestionService
from src.utils.schemas import AudioIngestionPayload, SpeakerRole


def test_normal_ingestion_generates_unique_ids_and_canonical_roles():
    service = ConversationIngestionService()
    payload = {
        "call_id": "CALL-ING-100",
        "agent_id": "agent-alpha",
        "call_timestamp": "2026-12-05T10:00:00Z",
        "turns": [
            {"speaker": "bot", "text": "Hello, this call is recorded.", "timestamp": "2026-12-05T10:00:02Z"},
            {"speaker": "customer", "text": "Check my EMI please.", "timestamp": "2026-12-05T10:00:08Z"},
        ],
    }
    first = service.ingest_raw(payload)
    second = service.ingest_raw(payload)

    assert first.conversation_id != second.conversation_id
    assert first.idempotency_key == second.idempotency_key
    assert first.turns[0].speaker == SpeakerRole.AGENT
    assert first.turns[1].speaker == SpeakerRole.USER
    assert not first.is_incomplete
    assert first.data_quality_issues == []


def test_empty_and_malformed_transcripts_are_flagged_not_discarded():
    service = ConversationIngestionService()

    empty_conv = service.ingest_raw({"call_id": "EMPTY-1", "turns": []})
    assert empty_conv.is_incomplete is True
    assert "empty_transcript" in empty_conv.data_quality_issues

    bad_type = service.ingest_raw("not-a-dict")  # type: ignore[arg-type]
    assert bad_type.is_incomplete is True
    assert "malformed_payload_not_dict" in bad_type.data_quality_issues

    missing_turns = service.ingest_raw({"call_id": "BAD-TURNS", "turns": ["raw-str"]})
    assert missing_turns.is_incomplete is True
    assert "malformed_turn_at_0" in missing_turns.data_quality_issues


def test_missing_timestamps_and_speaker_roles_are_preserved():
    service = ConversationIngestionService()
    conv = service.ingest_raw(
        {
            "turns": [
                {"speaker": "", "text": "Hello, welcome to support."},
                {"speaker": None, "text": "My loan status?", "timestamp": "invalid-date"},
            ]
        }
    )
    assert conv.is_incomplete is True
    assert "missing_call_id" in conv.data_quality_issues
    assert "missing_or_invalid_call_timestamp" in conv.data_quality_issues
    assert conv.turns[0].speaker == SpeakerRole.UNKNOWN
    assert conv.turns[0].speaker_missing is True
    assert conv.turns[0].timestamp_missing is True
    assert conv.turns[1].timestamp_missing is True


def test_audio_asr_adapter_integration_and_stub():
    service = ConversationIngestionService(audio_adapter=SimulatedASRAdapter())
    audio_payload = AudioIngestionPayload(
        call_id="AUDIO-55",
        agent_id="voice-asr-agent",
        audio_uri="s3://calls/2026/audio-55.wav",
        call_timestamp="2026-12-05T11:00:00Z",
        metadata={
            "is_synthetic": True,
            "simulated_turns": [
                {"speaker": "agent", "text": "This call is recorded for compliance.", "timestamp": "2026-12-05T11:00:01Z", "asr_confidence": 0.96},
                {"speaker": "user", "text": "Thanks.", "timestamp": "2026-12-05T11:00:05Z", "asr_confidence": 0.91},
            ],
        },
    )
    conv = service.ingest_audio(audio_payload)
    assert conv.channel == "voice_audio_asr"
    assert conv.metadata["asr_adapter"] == "SimulatedASRAdapter"
    assert len(conv.turns) == 2
    assert conv.turns[0].asr_confidence == 0.96

    stub = WhisperASRAdapterStub()
    try:
        stub.transcribe(audio_payload)
        assert False, "Expected NotImplementedError"
    except NotImplementedError:
        pass

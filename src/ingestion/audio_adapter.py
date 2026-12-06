"""Extensible Audio-to-Text (ASR) adapter interface for future audio ingestion."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, Dict, List, Optional

from src.utils.schemas import AudioIngestionPayload, ConversationInput, TranscriptTurn


class AudioTranscriptionAdapter(ABC):
    """Abstract interface allowing audio streams/files to plug into transcript ingestion."""

    @abstractmethod
    def transcribe(self, payload: AudioIngestionPayload) -> ConversationInput:
        """Convert an audio reference payload into a structured ConversationInput."""


class SimulatedASRAdapter(AudioTranscriptionAdapter):
    """Reference ASR adapter for testing and offline simulation without GPU/audio codecs."""

    def __init__(
        self,
        transcript_provider: Optional[Callable[[AudioIngestionPayload], List[Dict[str, object]]]] = None,
    ) -> None:
        self._transcript_provider = transcript_provider

    def transcribe(self, payload: AudioIngestionPayload) -> ConversationInput:
        raw_turns = (
            self._transcript_provider(payload)
            if self._transcript_provider is not None
            else payload.metadata.get("simulated_turns", [])
        )
        turns: List[TranscriptTurn] = []
        for idx, item in enumerate(raw_turns):
            if isinstance(item, dict):
                turns.append(
                    TranscriptTurn(
                        speaker=str(item.get("speaker", "unknown")),
                        text=str(item.get("text", "")),
                        timestamp=item.get("timestamp"),  # type: ignore[arg-type]
                        turn_index=idx,
                        asr_confidence=float(item.get("asr_confidence", 0.94)),
                    )
                )

        merged_metadata = dict(payload.metadata)
        merged_metadata.update(
            {
                "asr_adapter": "SimulatedASRAdapter",
                "audio_uri": payload.audio_uri,
                "sample_rate_hz": payload.sample_rate_hz,
                "language": payload.language,
                "diarization_enabled": payload.diarization_enabled,
            }
        )

        return ConversationInput(
            call_id=payload.call_id,
            agent_id=payload.agent_id,
            channel="voice_audio_asr",
            call_timestamp=payload.call_timestamp,
            turns=turns,
            metadata=merged_metadata,
            is_synthetic=bool(payload.metadata.get("is_synthetic", False)),
        )


class WhisperASRAdapterStub(AudioTranscriptionAdapter):
    """Placeholder production adapter showing how faster-whisper / Deepgram integrates."""

    def __init__(self, model_size: str = "base") -> None:
        self.model_size = model_size

    def transcribe(self, payload: AudioIngestionPayload) -> ConversationInput:
        raise NotImplementedError(
            "WhisperASRAdapterStub requires optional faster-whisper/ffmpeg runtime dependencies. "
            "Configure an active ASR backend or submit structured transcripts."
        )

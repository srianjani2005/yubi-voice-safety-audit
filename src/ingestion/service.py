"""Conversation ingestion service unifying transcript and audio inputs."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.ingestion.audio_adapter import AudioTranscriptionAdapter, SimulatedASRAdapter
from src.ingestion.preprocessor import ConversationPreprocessor
from src.utils.schemas import AudioIngestionPayload, NormalizedConversation


class ConversationIngestionService:
    """Entry point for ingesting single, batch, or ASR-backed voice conversations."""

    def __init__(
        self,
        preprocessor: Optional[ConversationPreprocessor] = None,
        audio_adapter: Optional[AudioTranscriptionAdapter] = None,
    ) -> None:
        self.preprocessor = preprocessor or ConversationPreprocessor()
        self.audio_adapter = audio_adapter or SimulatedASRAdapter()

    def ingest_raw(
        self,
        raw_payload: Dict[str, Any],
        is_synthetic_override: Optional[bool] = None,
    ) -> NormalizedConversation:
        return self.preprocessor.preprocess(
            raw_payload, is_synthetic_override=is_synthetic_override
        )

    def ingest_batch(
        self,
        raw_payloads: List[Dict[str, Any]],
        is_synthetic_override: Optional[bool] = None,
    ) -> List[NormalizedConversation]:
        return [
            self.preprocessor.preprocess(
                payload, is_synthetic_override=is_synthetic_override
            )
            for payload in raw_payloads
        ]

    def ingest_audio(self, payload: AudioIngestionPayload) -> NormalizedConversation:
        transcript_input = self.audio_adapter.transcribe(payload)
        return self.preprocessor.preprocess(transcript_input.model_dump())

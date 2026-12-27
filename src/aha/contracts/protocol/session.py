from __future__ import annotations

from typing import Literal, TypeAlias

from openai.types.realtime import (
    RealtimeSessionCreateRequest,
    RealtimeTranscriptionSessionCreateRequest,
    SessionCreatedEvent,
    SessionUpdateEvent,
    SessionUpdatedEvent,
)
from openai.types.realtime.audio_transcription import AudioTranscription
from openai.types.realtime.realtime_audio_config import RealtimeAudioConfig
from openai.types.realtime.realtime_audio_config_input import (
    RealtimeAudioConfigInput,
)
from openai.types.realtime.realtime_audio_formats import (
    AudioPCM,
    AudioPCMA,
    AudioPCMU,
)
from openai.types.realtime.realtime_transcription_session_audio import (
    RealtimeTranscriptionSessionAudio,
)
from openai.types.realtime.realtime_transcription_session_audio_input import (
    RealtimeTranscriptionSessionAudioInput,
)
from pydantic import JsonValue


class AhaAudioPCM(AudioPCM):
    """Audio Harness PCM extension supporting 16 and 24 kHz input."""

    rate: Literal[16_000, 24_000] | None = None
    type: Literal["audio/pcm"] | None = None


# Pydantic validates the literal format tags. Avoid OpenAI's private request
# transformation metadata, which isn't needed by the WebSocket codec.
AhaAudioFormat: TypeAlias = AhaAudioPCM | AudioPCMU | AudioPCMA


class AhaAudioTranscription(AudioTranscription):
    """Transcription settings with a named soft prompt and engine-specific options."""

    soft_prompt: str | None = None
    extra: dict[str, JsonValue] | None = None


class AhaRealtimeAudioConfigInput(RealtimeAudioConfigInput):
    format: AhaAudioFormat | None = None
    transcription: AhaAudioTranscription | None = None


class AhaRealtimeAudioConfig(RealtimeAudioConfig):
    input: AhaRealtimeAudioConfigInput | None = None


class AhaRealtimeSessionCreateRequest(RealtimeSessionCreateRequest):
    audio: AhaRealtimeAudioConfig | None = None


class AhaRealtimeTranscriptionSessionAudioInput(
    RealtimeTranscriptionSessionAudioInput
):
    format: AhaAudioFormat | None = None
    transcription: AhaAudioTranscription | None = None


class AhaRealtimeTranscriptionSessionAudio(
    RealtimeTranscriptionSessionAudio
):
    input: AhaRealtimeTranscriptionSessionAudioInput | None = None


class AhaRealtimeTranscriptionSessionCreateRequest(
    RealtimeTranscriptionSessionCreateRequest
):
    audio: AhaRealtimeTranscriptionSessionAudio | None = None


AhaRealtimeSession: TypeAlias = (
    AhaRealtimeSessionCreateRequest
    | AhaRealtimeTranscriptionSessionCreateRequest
)


class AhaSessionUpdateEvent(SessionUpdateEvent):
    session: AhaRealtimeSession


class AhaSessionCreatedEvent(SessionCreatedEvent):
    session: AhaRealtimeSession


class AhaSessionUpdatedEvent(SessionUpdatedEvent):
    session: AhaRealtimeSession

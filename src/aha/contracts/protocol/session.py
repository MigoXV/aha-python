from __future__ import annotations

from typing import Annotated, Literal, TypeAlias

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
from openai.types.realtime.realtime_audio_input_turn_detection import SemanticVad, ServerVad
from openai.types.realtime.realtime_transcription_session_audio import (
    RealtimeTranscriptionSessionAudio,
)
from openai.types.realtime.realtime_transcription_session_audio_input import (
    RealtimeTranscriptionSessionAudioInput,
)
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, JsonValue, model_validator


class AhaAudioPCM(AudioPCM):
    """Audio Harness PCM extension supporting 16 and 24 kHz input."""

    rate: Literal[16_000, 24_000] | None = None
    type: Literal["audio/pcm"] | None = None


class AhaAudioOpus(BaseModel):
    """每条 WebSocket 二进制消息承载一个单声道 Opus 包，rate 为解码输出采样率。"""

    type: Literal["audio/opus"]
    rate: Literal[16_000, 24_000]


# Pydantic validates the literal format tags. Avoid OpenAI's private request
# transformation metadata, which isn't needed by the WebSocket codec.
AhaAudioFormat: TypeAlias = AhaAudioPCM | AudioPCMU | AudioPCMA


class AhaAudioTranscription(AudioTranscription):
    """Transcription settings with a named soft prompt and engine-specific options."""

    soft_prompt: str | None = None
    extra: dict[str, JsonValue] | None = None


_FrameCount: TypeAlias = Annotated[int, Field(strict=True, gt=0)]


class AhaVadPostProcessing(BaseModel):
    """FireRedVAD 的流式后处理参数，时长和窗口以帧计。"""

    model_config = ConfigDict(extra="forbid")

    smooth_window_size: _FrameCount | None = None
    speech_threshold: float | None = Field(default=None, strict=True, ge=0, le=1)
    pad_start_frame: _FrameCount | None = None
    min_speech_frame: _FrameCount | None = None
    max_speech_frame: _FrameCount | None = None
    min_silence_frame: _FrameCount | None = None

    @model_validator(mode="after")
    def _check_duration_range(self) -> AhaVadPostProcessing:
        minimum = self.min_speech_frame
        maximum = self.max_speech_frame
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError("min_speech_frame must not exceed max_speech_frame")
        return self


class AhaServerVad(ServerVad):
    post_processing: AhaVadPostProcessing | None = None


def check_vad_post_processing(detection):
    # The upstream event models can still select a session without the AHA extension.
    extra = detection.model_extra or {}
    if "post_processing" in extra:
        if detection.type != "server_vad":
            raise ValueError("post_processing requires turn_detection.type=server_vad")
        if extra["post_processing"] is not None:
            AhaVadPostProcessing.model_validate(extra["post_processing"])
    return detection


_AhaTurnDetection: TypeAlias = Annotated[
    AhaServerVad | Annotated[SemanticVad, AfterValidator(check_vad_post_processing)],
    Field(discriminator="type"),
]


class AhaRealtimeAudioConfigInput(RealtimeAudioConfigInput):
    format: AhaAudioFormat | None = None
    transcription: AhaAudioTranscription | None = None
    turn_detection: _AhaTurnDetection | None = None


class AhaRealtimeAudioConfig(RealtimeAudioConfig):
    input: AhaRealtimeAudioConfigInput | None = None


class AhaRealtimeSessionCreateRequest(RealtimeSessionCreateRequest):
    audio: AhaRealtimeAudioConfig | None = None


class AhaRealtimeTranscriptionSessionAudioInput(
    RealtimeTranscriptionSessionAudioInput
):
    format: AhaAudioFormat | AhaAudioOpus | None = None
    transcription: AhaAudioTranscription | None = None
    turn_detection: _AhaTurnDetection | None = None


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

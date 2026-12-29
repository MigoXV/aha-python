from __future__ import annotations

from typing import Annotated, TypeAlias

from openai.types.realtime import RealtimeClientEvent, RealtimeServerEvent
from pydantic import AfterValidator, TypeAdapter

from .aha_v1 import (
    AhaDiarizationClusterAssignment,
    AhaDiarizationClusterCompletedEvent,
    AhaDiarizationClusterFailedEvent,
    AhaDiarizationLocalCompletedEvent,
    AhaDiarizationLocalDeltaEvent,
    AhaDiarizationLocalFailedEvent,
    AhaDiarizationSegment,
    AhaError,
    AhaAgentBackendApprovalResponseEvent,
    AhaAgentBackendCancelEvent,
    AhaAgentBackendQuestionResponseEvent,
    AhaInputAudioTranscriptionInterimClearedEvent,
    AhaInputAudioTranscriptionInterimEvent,
    AhaSpeakerTranscriptionCompletedEvent,
    AhaSpeakerTranscriptionDeltaEvent,
    AhaSpeakerTranscriptionFailedEvent,
    AhaSpeakerFilterFailedEvent,
    AhaSpeakerFilterMatchedEvent,
    AhaSpeakerFilterRejectedEvent,
    AhaV1ServerEvent,
    AhaV1ServerEventBase,
    AhaV1ClientEvent,
    AhaVadPhysicalSpeechStartedEvent,
    AhaVadPhysicalSpeechStoppedEvent,
    AhaVadTurnCompletedEvent,
    AhaVadProgressEvent,
    AhaVectorObservation,
    AhaVectorSearchCompletedEvent,
    AhaVectorSearchFailedEvent,
    AhaVectorSearchGroup,
)
from .session import (
    AhaAudioOpus,
    AhaAudioPCM,
    AhaAudioTranscription,
    AhaRealtimeSession,
    AhaRealtimeSessionCreateRequest,
    AhaRealtimeTranscriptionSessionCreateRequest,
    AhaServerVad,
    AhaSessionCreatedEvent,
    AhaSessionUpdateEvent,
    AhaSessionUpdatedEvent,
    AhaVadPostProcessing,
    check_vad_post_processing,
)


def _check_session_extensions(event):
    # OpenAI's fallback session models accept unknown fields without validation.
    if event.type in ("session.update", "session.created", "session.updated"):
        audio = getattr(event.session, "audio", None)
        audio_input = getattr(audio, "input", None)
        config = getattr(audio_input, "transcription", None)
        if config is not None and "extra" in (config.model_extra or {}):
            AhaAudioTranscription.model_validate({"extra": config.model_extra["extra"]})
        detection = getattr(audio_input, "turn_detection", None)
        if detection is not None:
            check_vad_post_processing(detection)
    return event


AhaRealtimeClientEvent: TypeAlias = (
    AhaSessionUpdateEvent | AhaV1ClientEvent
    | Annotated[RealtimeClientEvent, AfterValidator(_check_session_extensions)]
)
AhaRealtimeServerEvent: TypeAlias = (
    AhaSessionCreatedEvent
    | AhaSessionUpdatedEvent
    | AhaV1ServerEvent
    | Annotated[RealtimeServerEvent, AfterValidator(_check_session_extensions)]
)

AHA_REALTIME_SESSION_ADAPTER = TypeAdapter(AhaRealtimeSession)
AHA_REALTIME_CLIENT_EVENT_ADAPTER = TypeAdapter(AhaRealtimeClientEvent)
AHA_REALTIME_SERVER_EVENT_ADAPTER = TypeAdapter(AhaRealtimeServerEvent)

__all__ = [
    "AHA_REALTIME_CLIENT_EVENT_ADAPTER",
    "AHA_REALTIME_SERVER_EVENT_ADAPTER",
    "AHA_REALTIME_SESSION_ADAPTER",
    "AhaAudioOpus",
    "AhaAudioPCM",
    "AhaAudioTranscription",
    "AhaAgentBackendApprovalResponseEvent",
    "AhaAgentBackendCancelEvent",
    "AhaAgentBackendQuestionResponseEvent",
    "AhaDiarizationClusterAssignment",
    "AhaDiarizationClusterCompletedEvent",
    "AhaDiarizationClusterFailedEvent",
    "AhaDiarizationLocalCompletedEvent",
    "AhaDiarizationLocalDeltaEvent",
    "AhaDiarizationLocalFailedEvent",
    "AhaDiarizationSegment",
    "AhaError",
    "AhaInputAudioTranscriptionInterimClearedEvent",
    "AhaInputAudioTranscriptionInterimEvent",
    "AhaRealtimeClientEvent",
    "AhaRealtimeServerEvent",
    "AhaRealtimeSession",
    "AhaRealtimeSessionCreateRequest",
    "AhaRealtimeTranscriptionSessionCreateRequest",
    "AhaServerVad",
    "AhaSessionCreatedEvent",
    "AhaSessionUpdateEvent",
    "AhaSessionUpdatedEvent",
    "AhaSpeakerTranscriptionCompletedEvent",
    "AhaSpeakerTranscriptionDeltaEvent",
    "AhaSpeakerTranscriptionFailedEvent",
    "AhaSpeakerFilterFailedEvent",
    "AhaSpeakerFilterMatchedEvent",
    "AhaSpeakerFilterRejectedEvent",
    "AhaV1ServerEvent",
    "AhaV1ServerEventBase",
    "AhaVadPhysicalSpeechStartedEvent",
    "AhaVadPhysicalSpeechStoppedEvent",
    "AhaVadTurnCompletedEvent",
    "AhaVadProgressEvent",
    "AhaVadPostProcessing",
    "AhaVectorObservation",
    "AhaVectorSearchCompletedEvent",
    "AhaVectorSearchFailedEvent",
    "AhaVectorSearchGroup",
]

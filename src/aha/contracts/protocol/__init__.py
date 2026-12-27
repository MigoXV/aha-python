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
    AhaAudioPCM,
    AhaAudioTranscription,
    AhaRealtimeSession,
    AhaRealtimeSessionCreateRequest,
    AhaRealtimeTranscriptionSessionCreateRequest,
    AhaSessionCreatedEvent,
    AhaSessionUpdateEvent,
    AhaSessionUpdatedEvent,
)


def _check_transcription_extra(event):
    # OpenAI's fallback session models accept unknown fields without validation.
    if event.type in ("session.update", "session.created", "session.updated"):
        audio = getattr(event.session, "audio", None)
        config = getattr(getattr(audio, "input", None), "transcription", None)
        if config is not None and "extra" in (config.model_extra or {}):
            AhaAudioTranscription.model_validate({"extra": config.model_extra["extra"]})
    return event


AhaRealtimeClientEvent: TypeAlias = (
    AhaSessionUpdateEvent | AhaV1ClientEvent
    | Annotated[RealtimeClientEvent, AfterValidator(_check_transcription_extra)]
)
AhaRealtimeServerEvent: TypeAlias = (
    AhaSessionCreatedEvent
    | AhaSessionUpdatedEvent
    | AhaV1ServerEvent
    | Annotated[RealtimeServerEvent, AfterValidator(_check_transcription_extra)]
)

AHA_REALTIME_SESSION_ADAPTER = TypeAdapter(AhaRealtimeSession)
AHA_REALTIME_CLIENT_EVENT_ADAPTER = TypeAdapter(AhaRealtimeClientEvent)
AHA_REALTIME_SERVER_EVENT_ADAPTER = TypeAdapter(AhaRealtimeServerEvent)

__all__ = [
    "AHA_REALTIME_CLIENT_EVENT_ADAPTER",
    "AHA_REALTIME_SERVER_EVENT_ADAPTER",
    "AHA_REALTIME_SESSION_ADAPTER",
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
    "AhaVectorObservation",
    "AhaVectorSearchCompletedEvent",
    "AhaVectorSearchFailedEvent",
    "AhaVectorSearchGroup",
]

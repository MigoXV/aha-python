import json

import pytest
from pydantic import ValidationError

from aha._common import encode_event, parse_event
from aha._resources import Resources
from aha.contracts import AHA_REALTIME_SERVER_EVENT_ADAPTER, AhaServerVad, AhaVadPostProcessing
from aha.contracts.json_codec import decode_client_event, decode_server_event, encode_server_event


@pytest.mark.parametrize(
    "value", [{}, {"turn_detection": None}, {"turn_detection": {"type": "server_vad"}}]
)
def test_client_json_preserves_presence(value):
    event = {
        "type": "session.update",
        "event_id": "cfg",
        "session": {"type": "transcription", "audio": {"input": value}},
    }
    _, wire = encode_event(event, 65536)
    decoded = decode_client_event(json.loads(wire)).model_dump(
        mode="python", exclude_unset=True
    )
    assert decoded == event


def test_nested_pcm_and_final_cluster_null():
    event = {
        "type": "conversation.item.create",
        "item": {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_audio", "audio": b"\0\xff"}],
        },
    }
    _, wire = encode_event(event, 65536)
    assert decode_client_event(json.loads(wire)).item.content[0].audio == b"\0\xff"
    cluster = {
        "type": "x_aha.diarization.cluster.completed",
        "event_id": "e",
        "revision": 2,
        "replaces_revision": None,
        "full_snapshot": True,
        "assignments": [],
    }
    assert encode_server_event(parse_event(json.dumps(cluster))) == cluster


def test_client_preserves_optional_extensions_but_server_stays_strict():
    event = {
        "type": "x_aha.vad.progress",
        "event_id": "e",
        "processed_audio_ms": 10,
        "future_field": {"v": 1},
    }
    assert parse_event(json.dumps(event)).model_extra["future_field"] == {"v": 1}
    with pytest.raises(ValidationError):
        AHA_REALTIME_SERVER_EVENT_ADAPTER.validate_python(event)


def test_resource_commands_match_current_contract():
    events = []

    def send(event):
        identifier, raw = encode_event(event, 65536)
        events.append(json.loads(raw))
        return identifier

    resources = Resources(send)
    resources.session.update({"type": "realtime"})
    resources.input_audio_buffer.append(b"\0\0")
    resources.input_audio_buffer.clear()
    resources.input_audio_buffer.commit()
    resources.conversation.item.create(
        {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": "hello"}],
        }
    )
    resources.conversation.item.retrieve("i")
    resources.conversation.item.delete("i")
    resources.conversation.item.truncate("i", 100)
    resources.response.create()
    resources.response.cancel("r")
    resources.tools.submit_output("c", "ok")
    resources.tools.respond_approval("a", True)
    resources.agent_backend.respond_approval("r", "a", False)
    resources.agent_backend.respond_question(
        "r", [{"id": "q", "selected": ["yes"], "custom": None}]
    )
    resources.agent_backend.cancel()
    assert len({event["event_id"] for event in events}) == len(events)
    for event in events:
        decode_client_event(event)


def test_transcription_session_round_trip_preserves_null_and_vendor_fields():
    from aha.contracts.json_codec import decode_server_event, encode_client_event

    session = {
        "type": "transcription",
        "audio": {"input": {
            "format": {"type": "audio/pcm", "rate": 16000},
            "transcription": {"model": "qwen3-asr", "language": "zh", "prompt": "昇腾"},
            "turn_detection": None,
        }},
    }
    update = {"type": "session.update", "session": session}
    assert encode_client_event(decode_client_event(update)) == update
    updated = {
        "type": "session.updated", "event_id": "e",
        "session": {**session, "id": "sess_test", "object": "realtime.transcription_session"},
    }
    assert encode_server_event(decode_server_event(updated)) == updated


def test_explicit_null_in_standard_event_is_not_dropped():
    from aha.contracts.json_codec import decode_server_event

    payload = {"type": "input_audio_buffer.committed", "event_id": "e",
               "item_id": "i", "previous_item_id": None}
    assert encode_server_event(decode_server_event(payload)) == payload


@pytest.mark.parametrize("path", ["audio", "audio.input", "audio.input.transcription"])
def test_invalid_transcription_session_reports_field(path):
    from aha._common import AudioFormat, initial_config

    value = None
    for name in reversed(path.split(".")):
        value = {name: value}
    with pytest.raises(ValueError, match="session." + path):
        initial_config("qwen3-asr", True, AudioFormat(), value)


@pytest.mark.parametrize("kind", ["transcription", "realtime"])
@pytest.mark.parametrize("selection", [{}, {"soft_prompt": "names"}, {"soft_prompt": None}])
def test_soft_prompt_is_independent_of_text(kind, selection):
    from aha.contracts import AhaAudioTranscription
    from aha.contracts.json_codec import decode_server_event

    transcription = {"model": "qwen3-asr", "prompt": "陈宁、MANAS", **selection}
    session = {"type": kind, "audio": {"input": {"transcription": transcription}}}
    event = {"type": "session.update", "event_id": "cfg", "session": session}
    _, wire = encode_event(event, 65536)
    assert json.loads(wire) == event
    config = decode_client_event(json.loads(wire)).session.audio.input.transcription
    assert isinstance(config, AhaAudioTranscription)
    assert config.soft_prompt == selection.get("soft_prompt")
    updated = {**event, "type": "session.updated"}
    assert encode_server_event(decode_server_event(updated)) == updated


@pytest.mark.parametrize("kind", ["transcription", "realtime"])
@pytest.mark.parametrize("extra", [None, {}, {"beam": 5, "nested": {"items": ["张三", True, 0.5, None]}}])
def test_transcription_extra_round_trip(kind, extra):
    from aha.contracts.json_codec import decode_server_event

    config = {"soft_prompt": "names", "extra": extra}
    session = {"type": kind, "audio": {"input": {"transcription": config}}}
    event = {"type": "session.update", "event_id": "cfg", "session": session}
    _, wire = encode_event(event, 65536)
    assert json.loads(wire) == event
    parsed = decode_client_event(json.loads(wire)).session.audio.input.transcription
    assert "extra" in parsed.model_fields_set
    assert parsed.extra == extra
    updated = {**event, "type": "session.updated"}
    assert encode_server_event(decode_server_event(updated)) == updated


@pytest.mark.parametrize("extra", [[], "bad", {"nested": [b"pcm"]}])
def test_transcription_extra_requires_json_object(extra):
    from aha.contracts.json_codec import decode_server_event

    audio = {"input": {"transcription": {"extra": extra}}}
    session = {"type": "transcription", "audio": audio}
    with pytest.raises(ValidationError):
        encode_event({"type": "session.update", "session": session}, 65536)
    with pytest.raises(ValidationError):
        decode_server_event({"type": "session.updated", "session": session, "event_id": "e"})


@pytest.mark.parametrize("kind", ["transcription", "realtime"])
@pytest.mark.parametrize("post_processing", [
    {
        "smooth_window_size": 5, "speech_threshold": 0.5, "pad_start_frame": 5,
        "min_speech_frame": 8, "max_speech_frame": 2_000, "min_silence_frame": 20,
    },
    None,
])
def test_vad_post_processing_round_trip(kind, post_processing):
    settings = {
        "type": "server_vad", "threshold": 0.5, "prefix_padding_ms": 300,
        "silence_duration_ms": 650, "post_processing": post_processing,
    }
    session = {"type": kind, "audio": {"input": {"turn_detection": settings}}}
    event = {"type": "session.update", "session": session, "event_id": "cfg"}
    _, encoded = encode_event(event, 65536)
    assert json.loads(encoded) == event
    vad = decode_client_event(event).session.audio.input.turn_detection
    assert isinstance(vad, AhaServerVad)
    assert "post_processing" in vad.model_fields_set
    expected = AhaVadPostProcessing(**post_processing) if post_processing is not None else None
    assert vad.post_processing == expected
    updated = {**event, "type": "session.updated"}
    parsed = decode_server_event(updated)
    assert parsed.session.audio.input.turn_detection.post_processing == expected
    assert encode_server_event(parsed) == updated


@pytest.mark.parametrize("settings", [
    {"type": "server_vad", "post_processing": {"min_speech_frame": -1}},
    {"type": "server_vad", "post_processing": {"max_speech_frame": 0}},
    {"type": "server_vad", "post_processing": {"min_speech_frame": "8"}},
    {"type": "server_vad", "post_processing": {"min_speech_frame": 30, "max_speech_frame": 8}},
    {"type": "server_vad", "post_processing": {"min_speech_duration_ms": 80}},
    {"type": "server_vad", "post_processing": {"smooth_window_size": 0}},
    {"type": "server_vad", "post_processing": {"pad_start_frame": 1.5}},
    {"type": "server_vad", "post_processing": {"min_silence_frame": True}},
    {"type": "server_vad", "post_processing": {"speech_threshold": 1.01}},
    {"type": "semantic_vad", "post_processing": {}},
])
def test_vad_post_processing_rejects_invalid_client_config(settings):
    session = {"type": "transcription", "audio": {"input": {"turn_detection": settings}}}
    event = {"type": "session.update", "session": session, "event_id": "cfg"}
    with pytest.raises(ValidationError):
        encode_event(event, 65536)
    with pytest.raises(ValidationError):
        decode_client_event(event)

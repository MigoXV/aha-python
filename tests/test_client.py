from __future__ import annotations

import asyncio
import base64
import json
import socket
import threading
import time
from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from websockets.client import ClientProtocol
from websockets.sync.server import serve
from websockets.uri import parse_uri

from aha import AsyncAudioHarness, AudioFormat, AudioHarness, Limits, UnknownEvent
from aha._common import AudioChunks, connection_url, encode_event, parse_event
from aha.client import _TLSClientConnection
from aha.errors import (
    ConnectionClosed,
    ConnectionLost,
    ConsumerBackpressure,
    HandshakeError,
    ProtocolError,
)


@pytest.mark.parametrize("close_before_write", [False, True])
def test_sync_tls_reads_only_after_upgrade_write_or_close(close_before_write):
    client, server = socket.socketpair()
    with client, server:
        server.settimeout(1)
        sock = Mock(wraps=client)
        reading = threading.Event()

        def recv(size):
            reading.set()
            return client.recv(size)

        sock.recv.side_effect = recv
        protocol = ClientProtocol(parse_uri("wss://localhost/v1/realtime"))
        connection = _TLSClientConnection(sock, protocol)
        try:
            assert not reading.wait(0.05)
            if not close_before_write:
                with connection.send_context(expected_state=protocol.state):
                    protocol.send_request(protocol.connect())
                assert reading.wait(1)
                assert server.recv(4096).startswith(b"GET /v1/realtime HTTP/1.1")
        finally:
            connection.close_socket()
            connection.recv_events_thread.join(1)
        assert not connection.recv_events_thread.is_alive()


@contextmanager
def endpoint(mode="normal"):
    received = []
    requests = []
    disconnected = threading.Event()

    def handler(ws):
        requests.append(ws.request)
        try:
            if mode == "no_handshake":
                for _ in ws:
                    pass
                return
            ws.send(
                json.dumps(
                    {
                        "type": "session.created",
                        "event_id": "created",
                        "session": {"type": "transcription"},
                    }
                )
            )
            for raw in ws:
                if isinstance(raw, bytes):
                    received.append(raw)
                    continue
                event = json.loads(raw)
                received.append(event)
                if event["type"] == "session.update":
                    if mode == "reject":
                        ws.send(
                            json.dumps(
                                {
                                    "type": "error",
                                    "event_id": "err",
                                    "error": {
                                        "type": "invalid_request_error",
                                        "message": "bad config",
                                        "event_id": event["event_id"],
                                    },
                                }
                            )
                        )
                        continue
                    session = event["session"]
                    if mode == "pcm_only":
                        session = deepcopy(session)
                        session["audio"]["input"]["format"]["type"] = "audio/pcm"
                    ws.send(
                        json.dumps(
                            {
                                "type": "session.updated",
                                "event_id": "updated",
                                "session": session,
                            }
                        )
                    )
                    if mode == "flood":
                        for n in range(100):
                            ws.send(
                                json.dumps(
                                    {
                                        "type": "future.event",
                                        "event_id": str(n),
                                        "data": "x" * 100,
                                    }
                                )
                            )
                elif event["type"] == "input_audio_buffer.commit":
                    if mode == "disconnect":
                        ws.close()
                        return
                    if mode == "malformed":
                        ws.send("not-json")
                        continue
                    ws.send(
                        json.dumps(
                            {
                                "type": "error",
                                "event_id": "recoverable",
                                "error": {
                                    "type": "invalid_request_error",
                                    "message": "example",
                                },
                            }
                        )
                    )
                    ws.send(
                        json.dumps(
                            {
                                "type": "conversation.item.input_audio_transcription.completed",
                                "event_id": "text",
                                "item_id": "i",
                                "content_index": 0,
                                "transcript": "你好",
                                "usage": {"type": "duration", "seconds": 1},
                            }
                        )
                    )
                    time.sleep(0.02)
                    ws.send(
                        json.dumps(
                            {
                                "type": "x_aha.diarization.cluster.completed",
                                "event_id": "late",
                                "revision": 1,
                                "replaces_revision": None,
                                "full_snapshot": True,
                                "assignments": [],
                            }
                        )
                    )
                    ws.send(
                        json.dumps(
                            {
                                "type": "response.output_audio.delta",
                                "event_id": "audio",
                                "response_id": "r",
                                "item_id": "out",
                                "output_index": 0,
                                "content_index": 0,
                                "delta": "AAEC/w==",
                            }
                        )
                    )
                    ws.send(
                        json.dumps(
                            {
                                "type": "future.event",
                                "event_id": "last",
                                "detail": {"kept": True},
                            }
                        )
                    )
        except Exception:
            if not ws.close_code:
                raise
        finally:
            disconnected.set()

    with serve(handler, "127.0.0.1", 0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield (
                f"ws://127.0.0.1:{server.socket.getsockname()[1]}",
                received,
                requests,
                disconnected,
            )
        finally:
            server.shutdown()
            thread.join(2)
            assert not thread.is_alive()


@pytest.mark.parametrize("asynchronous", [False, True])
def test_pcm_events_helpers_and_connection_lifecycle(asynchronous):
    pcm = bytes(range(256)) * 9 + b"\0\0"
    with endpoint() as (url, received, requests, disconnected):

        async def async_case():
            async with AsyncAudioHarness(
                base_url=url + "/v1?tenant=one", api_key="test", proxy=None
            ) as client:
                async with client.transcriptions.connect(
                    model="会议 模型", audio=AudioFormat.pcm16(16000)
                ) as connection:

                    async def chunks():
                        yield pcm[:1]
                        yield pcm[1:1500]
                        yield pcm[1500:]

                    await connection.send_audio(chunks())
                    await connection.input_audio_buffer.commit()
                    result = []
                    async for event in connection.events():
                        result.append(event)
                        if event.type == "future.event":
                            break
                    await connection.agent_backend.respond_approval(
                        "request", "approval", True
                    )
                    await connection.tools.submit_output("call", "done")
                    await connection.tools.respond_approval("approval", True)
                    await connection.response.cancel("r")
                with pytest.raises(ConnectionClosed):
                    await connection.send_audio(b"\0\0")
                return result

        def sync_case():
            with AudioHarness(
                base_url=url + "/v1?tenant=one", api_key="test", proxy=None
            ) as client:
                with client.transcriptions.connect(
                    model="会议 模型", audio=AudioFormat.pcm16(16000)
                ) as connection:
                    connection.send_audio([pcm[:1], pcm[1:1500], pcm[1500:]])
                    connection.input_audio_buffer.commit()
                    result = []
                    for event in connection.events():
                        result.append(event)
                        if event.type == "future.event":
                            break
                    connection.agent_backend.respond_approval(
                        "request", "approval", True
                    )
                    connection.tools.submit_output("call", "done")
                    connection.tools.respond_approval("approval", True)
                    connection.response.cancel("r")
                with pytest.raises(ConnectionClosed):
                    connection.send_audio(b"\0\0")
                return result

        result = asyncio.run(async_case()) if asynchronous else sync_case()
        assert disconnected.wait(2)
        assert [e.type for e in result][:2] == ["session.created", "session.updated"]
        assert [e.type for e in result][2:5] == [
            "error",
            "conversation.item.input_audio_transcription.completed",
            "x_aha.diarization.cluster.completed",
        ]
        assert result[-2].delta == b"\0\1\2\xff"
        assert isinstance(result[-1], UnknownEvent)
        assert result[-1].raw["detail"] == {"kept": True}
        audio = [
            base64.b64decode(e["audio"])
            for e in received
            if e["type"] == "input_audio_buffer.append"
        ]
        assert b"".join(audio) == pcm
        assert all(len(chunk) <= 640 for chunk in audio)
        assert sum(e["type"] == "input_audio_buffer.commit" for e in received) == 1
        assert (
            received[0]["session"]["audio"]["input"]["transcription"]["model"]
            == "会议 模型"
        )
        assert requests[0].headers["Authorization"] == "Bearer test"
        assert parse_qs(urlsplit(requests[0].path).query) == {
            "tenant": ["one"],
            "intent": ["transcription"],
            "x_aha": ["v1"],
        }


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize(
    "mode,error", [("disconnect", ConnectionLost), ("malformed", ProtocolError)]
)
def test_failures_do_not_reconnect(asynchronous, mode, error):
    with endpoint(mode) as (url, received, requests, disconnected):

        async def run():
            async with AsyncAudioHarness(base_url=url, proxy=None) as client:
                async with client.realtime.connect(model="agent") as connection:
                    await connection.input_audio_buffer.commit()
                    async for _ in connection.events():
                        pass

        with pytest.raises(error):
            if asynchronous:
                asyncio.run(run())
            else:
                with AudioHarness(base_url=url, proxy=None) as client:
                    with client.realtime.connect(model="agent") as connection:
                        connection.input_audio_buffer.commit()
                        list(connection.events())
        assert disconnected.wait(2)
        assert len(requests) == 1
        assert len(received) == 2


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("mode", ["reject", "no_handshake"])
def test_handshake_failure_releases_connection(asynchronous, mode):
    with endpoint(mode) as (url, _, _, disconnected):
        limits = Limits(connect_timeout=0.2)

        async def run():
            async with AsyncAudioHarness(
                base_url=url, limits=limits, proxy=None
            ) as client:
                async with client.transcriptions.connect(model="m"):
                    pytest.fail("must not connect")

        with pytest.raises(HandshakeError):
            if asynchronous:
                asyncio.run(run())
            else:
                with AudioHarness(base_url=url, limits=limits, proxy=None) as client:
                    with client.transcriptions.connect(model="m"):
                        pytest.fail("must not connect")
        assert disconnected.wait(2)


@pytest.mark.parametrize("asynchronous", [False, True])
def test_slow_consumer_is_bounded(asynchronous):
    with endpoint("flood") as (url, _, _, disconnected):
        limits = Limits(event_queue_count=3, consumer_timeout=0.05)

        async def run():
            async with AsyncAudioHarness(
                base_url=url, limits=limits, proxy=None
            ) as client:
                async with client.transcriptions.connect(model="m") as connection:
                    await asyncio.sleep(0.2)
                    async for _ in connection.events():
                        pass

        with pytest.raises(ConsumerBackpressure):
            if asynchronous:
                asyncio.run(run())
            else:
                with AudioHarness(base_url=url, limits=limits, proxy=None) as client:
                    with client.transcriptions.connect(model="m") as connection:
                        time.sleep(0.2)
                        list(connection.events())
        assert disconnected.wait(2)


async def test_single_consumer_and_cancelled_context():
    with endpoint() as (url, _, _, disconnected):
        async with AsyncAudioHarness(base_url=url, proxy=None) as client:
            with pytest.raises(asyncio.CancelledError):
                async with client.transcriptions.connect(model="m") as session:
                    iterator = session.events()
                    await anext(iterator)
                    with pytest.raises(RuntimeError):
                        await anext(session.events())
                    await iterator.aclose()
                    raise asyncio.CancelledError
        assert disconnected.wait(2)
        assert not [t for t in asyncio.all_tasks() if t.get_name() == "aha-events"]


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("rate", [16000, 24000])
def test_opus_packets_are_raw_binary_websocket_messages(asynchronous, rate):
    # 同一连接依次发送 20、40、60、120 ms 的单声道 CELT 静音包。
    frame = b"\xff\xfe"
    packets = [b"\xf8" + frame, b"\xf9" + frame * 2,
               b"\xfb\x03" + frame * 3, b"\xfb\x06" + frame * 6]
    append = {"type": "input_audio_buffer.append", "audio": packets[3]}
    with endpoint() as (url, received, requests, disconnected):
        audio_format = AudioFormat.opus(rate)

        async def async_case():
            async with AsyncAudioHarness(base_url=url, proxy=None) as client:
                async with client.transcriptions.connect(model="qwen3-asr", audio=audio_format) as session:
                    async def source():
                        yield packets[0]
                        yield packets[1]

                    await session.send_audio(source())
                    await session.send_audio(packets[2:])
                    assert await session.input_audio_buffer.append(packets[2]) is None
                    assert (await session.input_audio_buffer.clear()).startswith("evt_")
                    assert await session.send(append) is None
                    assert (await session.input_audio_buffer.commit()).startswith("evt_")
                    with pytest.raises(ValueError, match="Opus"):
                        await session.send_audio(b"")

        if asynchronous:
            asyncio.run(async_case())
        else:
            with AudioHarness(base_url=url, proxy=None) as client:
                with client.transcriptions.connect(model="qwen3-asr", audio=audio_format) as session:
                    session.send_audio(packets[0])
                    session.send_audio(packets[1:])
                    assert session.input_audio_buffer.append(packets[2]) is None
                    assert session.input_audio_buffer.clear().startswith("evt_")
                    assert session.send(append) is None
                    assert session.input_audio_buffer.commit().startswith("evt_")
                    with pytest.raises(ValueError, match="Opus"):
                        session.input_audio_buffer.append(b"")

        assert disconnected.wait(2)
        assert parse_qs(urlsplit(requests[0].path).query)["x_aha"] == ["v1"]
        assert received[0]["session"]["audio"]["input"] == {
            "format": {"type": "audio/opus", "rate": rate},
            "transcription": {"model": "qwen3-asr"},
        }
        assert received[1:5] == packets
        assert received[5] == packets[2]
        assert received[6]["type"] == "input_audio_buffer.clear"
        assert received[7] == packets[3]
        assert received[8]["type"] == "input_audio_buffer.commit"
        assert len(received) == 9


def test_opus_append_validates_binary_size_and_rejects_unrepresentable_fields():
    audio = AudioFormat.opus()
    packet = b"\xf8\xff\xfe"
    event = {"type": "input_audio_buffer.append", "audio": packet}
    identifier, raw = encode_event(event, len(packet), audio=audio)
    assert identifier is None and raw is packet
    with pytest.raises(ValueError, match="max_message_bytes"):
        encode_event(event, len(packet) - 1, audio=audio)
    for extra in ({"event_id": "id"}, {"metadata": {}}, {"audio": "AAAA"}, {"audio": b""}):
        with pytest.raises(ValueError, match="Opus"):
            encode_event({**event, **extra}, 1024, audio=audio)


@pytest.mark.parametrize("current,requested", [
    (AudioFormat.opus(), AudioFormat.pcm16()),
    (AudioFormat.pcm16(), AudioFormat.opus()),
    (AudioFormat.opus(), AudioFormat.opus(16000)),
])
def test_opus_format_is_selected_at_connection_time(current, requested):
    session = {"type": "transcription", "audio": {"input": {"format": requested.wire()}}}
    with pytest.raises(ValueError, match="Opus"):
        encode_event({"type": "session.update", "session": session}, 1024, audio=current)


@pytest.mark.parametrize("asynchronous", [False, True])
def test_opus_requires_server_format_confirmation(asynchronous):
    with endpoint("pcm_only") as (url, received, _, disconnected):
        audio_format = AudioFormat.opus()

        async def async_case():
            async with AsyncAudioHarness(base_url=url, proxy=None) as client:
                async with client.transcriptions.connect(model="qwen3-asr", audio=audio_format):
                    pytest.fail("server did not confirm Opus")

        with pytest.raises(HandshakeError, match="Opus"):
            if asynchronous:
                asyncio.run(async_case())
            else:
                with AudioHarness(base_url=url, proxy=None) as client:
                    with client.transcriptions.connect(model="qwen3-asr", audio=audio_format):
                        pytest.fail("server did not confirm Opus")
        assert disconnected.wait(2)
        assert [event["type"] for event in received] == ["session.update"]


def test_opus_requires_aha_transcription():
    with AudioHarness(base_url="ws://example.test", proxy=None) as client:
        with pytest.raises(ValueError, match="AHA"):
            client.transcriptions.connect(model="qwen3-asr", audio=AudioFormat.opus(), extensions=False)
        with pytest.raises(ValueError, match="转写"):
            client.realtime.connect(model="agent", audio=AudioFormat.opus())


def test_url_format_validation_and_pcm_tail():
    assert (
        connection_url("https://example.test/prefix/v1", "agent x", False, False, False)
        == "wss://example.test/prefix/v1/realtime?model=agent+x"
    )
    with pytest.raises(ValueError):
        AudioFormat.pcm16(48000)
    with pytest.raises(ValueError):
        Limits(send_timeout=float("inf"))
    framer = AudioChunks(AudioFormat.pcm16(16000), 20)
    list(framer.feed(b"x"))
    with pytest.raises(ValueError):
        framer.finish()
    with pytest.raises(ValueError):
        encode_event({"type": "input_audio_buffer.append", "audio": b"x" * 100}, 10)
    with pytest.raises(ProtocolError):
        parse_event('{"type":"x_aha.vad.progress","processed_audio_ms":-1}')


def test_contract_import_does_not_load_client():
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            "-c",
            "import aha.contracts, sys; assert 'aha.client' not in sys.modules; assert 'audio_harness' not in sys.modules",
        ],
        check=True,
    )


async def test_async_send_timeout_closes_transport():
    from aha._async_session import AsyncRealtimeSession
    from aha.errors import SendTimeout

    class Socket:
        closed = False

        async def send(self, raw):
            await asyncio.Event().wait()

        async def close(self):
            self.closed = True

    socket = Socket()
    session = AsyncRealtimeSession(socket, AudioFormat(), Limits(send_timeout=0.02))
    with pytest.raises(SendTimeout):
        await session.input_audio_buffer.commit()
    assert socket.closed


def test_sync_send_timeout_interrupts_blocked_native_send():
    from aha._sync_session import RealtimeSession
    from aha.errors import SendTimeout

    interrupted = threading.Event()

    class Socket:
        def shutdown(self, how):
            interrupted.set()

    class Connection:
        socket = Socket()

        def send(self, raw):
            assert interrupted.wait(2)
            raise OSError("interrupted")

    session = RealtimeSession(Connection(), AudioFormat(), Limits(send_timeout=0.02))
    with pytest.raises(SendTimeout):
        session.input_audio_buffer.commit()
    assert interrupted.is_set()


def test_sync_single_consumer_and_client_close():
    with endpoint() as (url, _, _, disconnected):
        client = AudioHarness(base_url=url, proxy=None)
        with client.transcriptions.connect(model="m") as session:
            events = session.events()
            next(events)
            with pytest.raises(RuntimeError):
                next(session.events())
            events.close()
            client.close()
            client.close()
            assert session._reader is not None and not session._reader.is_alive()
        assert disconnected.wait(2)
        with pytest.raises(ConnectionClosed):
            with client.transcriptions.connect(model="m"):
                pytest.fail("closed client")

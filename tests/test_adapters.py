import httpx
import pytest

from aha import AsyncAudioHarness, AudioHarness, Limits
from aha.contracts import TranscriptionAdapter, TranscriptionAdapterList
from aha.errors import ConnectionClosed, ProtocolError


@pytest.mark.parametrize("base", [
    "https://example.test/gw", "wss://example.test/gw/v1/",
    "wss://example.test/gw/v1/realtime?intent=transcription&x_aha=v1",
])
def test_list_adapters(monkeypatch, base):
    def send(self, request):
        assert str(request.url) == "https://example.test/gw/v1/audio/transcriptions/adapters?tenant=a"
        assert request.headers["authorization"] == "Bearer test"
        assert request.headers["x-client"] == "demo"
        assert request.extensions["timeout"]["connect"] == 3
        return httpx.Response(200, json={"object": "list", "data": [
            {"object": "adapter", "id": "ml", "model": "qwen3-asr",
             "type": "prompt_tuning", "num_virtual_tokens": 64},
            {"object": "adapter", "id": "other", "model": "qwen3-asr", "type": "future"},
        ]})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    url = base + ("&" if "?" in base else "?") + "tenant=a"
    with AudioHarness(base_url=url, headers={"x-client": "demo"}, api_key="test",
                      limits=Limits(connect_timeout=3), proxy=None) as client:
        result = client.transcriptions.adapters.list()
        assert isinstance(result, TranscriptionAdapterList)
        assert isinstance(result.data[0], TranscriptionAdapter)
        assert result.data[0].num_virtual_tokens == 64
        assert result.data[1].num_virtual_tokens is None
    with pytest.raises(ConnectionClosed):
        client.transcriptions.adapters.list()


@pytest.mark.asyncio
async def test_async_list_and_errors(monkeypatch):
    responses = iter([
        httpx.Response(200, json={"object": "list", "data": []}),
        httpx.Response(404),
        httpx.Response(200, json={"object": "list", "data": [{}]}),
    ])

    async def send(self, request):
        assert str(request.url) == "http://example.test/v1/audio/transcriptions/adapters"
        return next(responses)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    async with AsyncAudioHarness(base_url="ws://example.test", proxy=None) as client:
        assert (await client.transcriptions.adapters.list()).data == []
        with pytest.raises(httpx.HTTPStatusError):
            await client.transcriptions.adapters.list()
        with pytest.raises(ProtocolError):
            await client.transcriptions.adapters.list()
    with pytest.raises(ConnectionClosed):
        await client.transcriptions.adapters.list()

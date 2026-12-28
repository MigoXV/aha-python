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


@pytest.mark.parametrize("asynchronous", [False, True])
async def test_adapter_writes(monkeypatch, tmp_path, asynchronous):
    from io import BytesIO

    uploaded = tmp_path / "x.safetensors"
    uploaded.write_bytes(b"original")
    replacement = BytesIO(b"replacement")
    calls = []
    result = {"object": "adapter", "type": "prompt_tuning", "model": "qwen3-asr",
              "id": "ml?#%", "num_virtual_tokens": 64}

    def send(self, request):
        calls.append(request.method)
        path = "/gw/v1/audio/transcriptions/adapters"
        if request.method != "POST":
            path += "/ml%3F%23%25"
        assert str(request.url) == "https://example.test" + path + "?tenant=a"
        assert request.headers["authorization"] == "Bearer test"
        if request.method == "DELETE":
            assert not request.content
            return httpx.Response(204)
        assert request.headers["content-type"].startswith("multipart/form-data; boundary=")
        assert b'name="file"' in request.content
        if request.method == "POST":
            assert b'name="id"\r\n\r\nml?#%' in request.content
            assert b"original" in request.content
        else:
            assert b'name="id"' not in request.content
            assert b"replacement" in request.content
        return httpx.Response(201 if request.method == "POST" else 200, json=result)

    async def async_send(self, request):
        await request.aread()
        return send(self, request)

    def sync_send(self, request):
        request.read()
        return send(self, request)

    options = dict(base_url="wss://example.test/gw/v1/realtime?tenant=a", api_key="test", proxy=None)
    if asynchronous:
        monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", async_send)
        async with AsyncAudioHarness(**options) as client:
            adapters = client.transcriptions.adapters
            created = await adapters.create(id=result["id"], file=uploaded)
            updated = await adapters.replace(created.id, file=replacement)
            assert await adapters.delete(updated.id) is None
        with pytest.raises(ConnectionClosed):
            await adapters.create(id="new", file=uploaded)
    else:
        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", sync_send)
        with AudioHarness(**options) as client:
            adapters = client.transcriptions.adapters
            created = adapters.create(id=result["id"], file=uploaded)
            updated = adapters.replace(created.id, file=replacement)
            assert adapters.delete(updated.id) is None
        with pytest.raises(ConnectionClosed):
            adapters.create(id="new", file=uploaded)
    assert created == updated == TranscriptionAdapter(**result)
    assert calls == ["POST", "PUT", "DELETE"]
    assert not replacement.closed


def test_adapter_write_errors(monkeypatch):
    responses = iter([httpx.Response(409), httpx.Response(200, json={}), httpx.Response(404)])

    def send(self, request):
        return next(responses)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    with AudioHarness(base_url="http://example.test", proxy=None) as client:
        adapters = client.transcriptions.adapters
        for invalid in ("", "..", ".", "a/b", "a b", "../models"):
            with pytest.raises(ValueError):
                adapters.delete(invalid)
        with pytest.raises(httpx.HTTPStatusError) as error:
            adapters.create("domain", file=b"payload")
        assert error.value.response.status_code == 409
        with pytest.raises(ProtocolError):
            adapters.replace("domain", file=b"payload")
        with pytest.raises(httpx.HTTPStatusError):
            adapters.delete("domain")

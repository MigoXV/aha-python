import httpx
import pytest

from aha import AsyncAudioHarness, AudioHarness, Limits
from pydantic import ValidationError

from aha.contracts import AdapterConfig, PromptTuningConfig, TranscriptionAdapter, TranscriptionAdapterList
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
             "type": "prompt_tuning", "config": {"num_virtual_tokens": 64},
             "details": "适合课程录音。\n覆盖 LoRA 等术语。"},
            {"object": "adapter", "id": "other", "model": "qwen3-asr", "type": "future"},
        ]})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    url = base + ("&" if "?" in base else "?") + "tenant=a"
    with AudioHarness(base_url=url, headers={"x-client": "demo"}, api_key="test",
                      limits=Limits(connect_timeout=3), proxy=None) as client:
        result = client.transcriptions.adapters.list()
        assert isinstance(result, TranscriptionAdapterList)
        assert isinstance(result.data[0], TranscriptionAdapter)
        assert result.data[0].config == PromptTuningConfig(num_virtual_tokens=64)
        assert result.data[0].details == "适合课程录音。\n覆盖 LoRA 等术语。"
        assert result.data[1].config is None
        assert result.data[1].description is None
        assert result.data[1].details is None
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
    details = "适合技术分享。\n覆盖 LoRA 等术语。"
    result = {"object": "adapter", "type": "prompt_tuning", "model": "qwen3-asr",
              "id": "ml?#%", "config": {"num_virtual_tokens": 64}, "description": "深度学习",
              "details": details}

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
            assert b'name="description"\r\n\r\n' + result["description"].encode() in request.content
            assert b'name="details"\r\n\r\n' + details.encode() in request.content
            return httpx.Response(201, json=result)
        else:
            assert b'name="id"' not in request.content
            assert b"replacement" in request.content
            assert b'name="description"' in request.content
            assert b'name="details"\r\n\r\n\r\n--' in request.content
            return httpx.Response(200, json={**result, "details": None})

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
            created = await adapters.create(
                id=result["id"], file=uploaded, description=result["description"], details=details,
            )
            updated = await adapters.replace(
                created.id, file=replacement, description=result["description"], details="",
            )
            assert await adapters.delete(updated.id) is None
        with pytest.raises(ConnectionClosed):
            await adapters.create(id="new", file=uploaded)
    else:
        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", sync_send)
        with AudioHarness(**options) as client:
            adapters = client.transcriptions.adapters
            created = adapters.create(
                id=result["id"], file=uploaded, description=result["description"], details=details,
            )
            updated = adapters.replace(
                created.id, file=replacement, description=result["description"], details="",
            )
            assert adapters.delete(updated.id) is None
        with pytest.raises(ConnectionClosed):
            adapters.create(id="new", file=uploaded)
    assert created == TranscriptionAdapter(**result)
    assert updated == TranscriptionAdapter(**{**result, "details": None})
    assert calls == ["POST", "PUT", "DELETE"]
    assert not replacement.closed


def test_adapter_write_errors(monkeypatch):
    responses = iter([httpx.Response(409), httpx.Response(200, json={}), httpx.Response(404)])

    def send(self, request):
        assert b'name="details"' not in request.read()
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


def test_adapter_details_limit_is_measured_in_utf8_bytes(monkeypatch):
    details = "词" * 10922 + "ab"

    def send(self, request):
        assert details.encode() in request.read()
        return httpx.Response(201, json={"object": "adapter", "id": "domain", "model": "qwen3-asr",
                                         "type": "prompt_tuning", "config": {"num_virtual_tokens": 64}})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    with AudioHarness(base_url="http://example.test", proxy=None) as client:
        adapters = client.transcriptions.adapters
        adapters.create("domain", file=b"payload", details=details)
        with pytest.raises(ValueError, match="32 KiB"):
            adapters.replace("domain", file=b"payload", details=details + "x")


def test_adapter_config_requires_nested_prompt_tuning_and_preserves_unknown_types():
    fields = dict(id="ml", object="adapter", model="qwen3-asr")
    prompt = TranscriptionAdapter(
        **fields, type="prompt_tuning", config={"num_virtual_tokens": 64},
    )
    assert isinstance(prompt.config, PromptTuningConfig)
    assert isinstance(prompt.config, AdapterConfig)
    assert prompt.config.num_virtual_tokens == 64
    assert prompt.model_dump()["config"] == {"num_virtual_tokens": 64}
    assert "num_virtual_tokens" not in prompt.model_dump()
    assert TranscriptionAdapter.model_validate_json(prompt.model_dump_json()) == prompt

    with pytest.raises(ValidationError):
        TranscriptionAdapter.model_validate({**fields, "type": "prompt_tuning", "num_virtual_tokens": 64})

    config = {"rank": 8, "num_virtual_tokens": 32}
    future = TranscriptionAdapter(**fields, type="lora", config=config)
    assert type(future.config) is AdapterConfig
    assert future.model_dump()["config"] == config
    assert TranscriptionAdapter.model_validate_json(future.model_dump_json()) == future

from __future__ import annotations

import asyncio
import ssl
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any, BinaryIO, Generic, TypeVar

import httpx
from pydantic import ValidationError
from websockets.asyncio.client import connect as async_connect
from websockets.sync.client import ClientConnection, connect as sync_connect

from ._async_session import AsyncRealtimeSession
from ._common import AudioFormat, Limits, adapters_url, connection_url, initial_config
from ._sync_session import RealtimeSession
from .contracts import TranscriptionAdapter, TranscriptionAdapterList
from .errors import ConnectionClosed, HandshakeError, ProtocolError

C = TypeVar("C")


class _TLSClientConnection(ClientConnection):
    """同步 WSS 先写完 Upgrade 请求，避免首读和首写在 TLS 套接字上竞争。"""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._request_sent = threading.Event()
        super().__init__(*args, **kwargs)

    def recv_events(self) -> None:
        # websockets 在构造时即启动读线程，随后才在调用线程发出握手请求。
        self._request_sent.wait()
        super().recv_events()

    def send_data(self) -> None:
        super().send_data()
        if not self._request_sent.is_set():
            self._request_sent.set()

    def close_socket(self) -> None:
        # 握手在首次写入前失败时也要唤醒读线程，以便连接正常退出。
        self._request_sent.set()
        super().close_socket()


class _ConnectResource(Generic[C]):
    def __init__(self, connect: Callable[..., C], transcription: bool) -> None:
        self._connect = connect
        self._transcription = transcription

    def connect(
        self,
        *,
        model: str,
        audio: AudioFormat | None = None,
        session: dict[str, Any] | None = None,
        extensions: bool = True,
        diagnostics: bool = False,
    ) -> C:
        """配置完成后返回连接；初始 session 事件仍会交付 events()。"""
        audio = audio or AudioFormat()
        if audio.encoding == "opus" and not (self._transcription and extensions):
            raise ValueError("Opus 仅用于开启 AHA 扩展的转写连接")
        return self._connect(
            model,
            self._transcription,
            audio,
            session,
            extensions,
            diagnostics,
        )


A = TypeVar("A")


class _Transcriptions(_ConnectResource[C], Generic[C, A]):
    def __init__(self, connect: Callable[..., C], adapters: A) -> None:
        super().__init__(connect, True)
        self.adapters = adapters


_Upload = str | Path | bytes | BinaryIO
_Result = TypeVar("_Result", TranscriptionAdapter, TranscriptionAdapterList)


def _parse_adapter(response: httpx.Response, model: type[_Result]) -> _Result:
    response.raise_for_status()
    try:
        return model.model_validate_json(response.content)
    except ValidationError as exc:
        raise ProtocolError("无效的转写适配器响应") from exc


def _check_id(value: str) -> str:
    if (not isinstance(value, str) or value in ("", ".", "..")
            or any(c in "/\\<>" or c.isspace() or not c.isprintable() for c in value)):
        raise ValueError("无效的适配器 ID")
    return value


def _upload(file: _Upload) -> dict[str, tuple[str, bytes, str]]:
    if isinstance(file, (str, Path)):
        data = Path(file).read_bytes()
    elif isinstance(file, bytes):
        data = file
    else:
        data = file.read()
    if not isinstance(data, bytes):
        raise TypeError("请使用二进制文件")
    return {"file": ("prompt.safetensors", data, "application/octet-stream")}


def _adapter_fields(description: str | None, details: str | None) -> dict[str, str]:
    if details is not None and len(details.encode("utf-8")) > 32 * 1024:
        raise ValueError("适配器 details 不能超过 32 KiB（UTF-8）")
    return {key: value for key, value in (("description", description), ("details", details))
            if value is not None}


class _Adapters:
    def __init__(self, client: _Client) -> None:
        self._client = client

    def list(self) -> TranscriptionAdapterList:
        url, options = self._client._adapter_request()
        with httpx.Client(**options) as client:
            return _parse_adapter(client.get(url), TranscriptionAdapterList)

    def create(
        self, id: str, *, file: _Upload, description: str | None = None,
        details: str | None = None,
    ) -> TranscriptionAdapter:
        url, options = self._client._adapter_request()
        with httpx.Client(**options) as client:
            response = client.post(
                url, data={"id": _check_id(id), **_adapter_fields(description, details)}, files=_upload(file)
            )
            return _parse_adapter(response, TranscriptionAdapter)

    def replace(
        self, id: str, *, file: _Upload, description: str | None = None,
        details: str | None = None,
    ) -> TranscriptionAdapter:
        url, options = self._client._adapter_request(_check_id(id))
        with httpx.Client(**options) as client:
            response = client.put(url, data=_adapter_fields(description, details), files=_upload(file))
            return _parse_adapter(response, TranscriptionAdapter)

    def delete(self, id: str) -> None:
        url, options = self._client._adapter_request(_check_id(id))
        with httpx.Client(**options) as client:
            client.delete(url).raise_for_status()


class _AsyncAdapters:
    def __init__(self, client: _Client) -> None:
        self._client = client

    async def list(self) -> TranscriptionAdapterList:
        url, options = self._client._adapter_request()
        async with httpx.AsyncClient(**options) as client:
            return _parse_adapter(await client.get(url), TranscriptionAdapterList)

    async def create(
        self, id: str, *, file: _Upload, description: str | None = None,
        details: str | None = None,
    ) -> TranscriptionAdapter:
        url, options = self._client._adapter_request()
        async with httpx.AsyncClient(**options) as client:
            response = await client.post(
                url, data={"id": _check_id(id), **_adapter_fields(description, details)},
                files=await asyncio.to_thread(_upload, file),
            )
            return _parse_adapter(response, TranscriptionAdapter)

    async def replace(
        self, id: str, *, file: _Upload, description: str | None = None,
        details: str | None = None,
    ) -> TranscriptionAdapter:
        url, options = self._client._adapter_request(_check_id(id))
        async with httpx.AsyncClient(**options) as client:
            response = await client.put(
                url, data=_adapter_fields(description, details), files=await asyncio.to_thread(_upload, file)
            )
            return _parse_adapter(response, TranscriptionAdapter)

    async def delete(self, id: str) -> None:
        url, options = self._client._adapter_request(_check_id(id))
        async with httpx.AsyncClient(**options) as client:
            (await client.delete(url)).raise_for_status()


class _Client:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        headers: dict[str, str] | None = None,
        ssl_context: ssl.SSLContext | None = None,
        proxy: str | bool | None = True,
        limits: Limits | None = None,
    ) -> None:
        self.base_url = base_url
        self.limits = limits or Limits()
        self._headers = dict(headers or {})
        if api_key is not None:
            if any(key.lower() == "authorization" for key in self._headers):
                raise ValueError("api_key 与 Authorization header 不能同时提供")
            self._headers["Authorization"] = f"Bearer {api_key}"
        self._ssl = ssl_context
        self._proxy = proxy
        self._closed = False

    def _check_open(self) -> None:
        if self._closed:
            raise ConnectionClosed("客户端已关闭")

    def _adapter_request(self, adapter_id: str | None = None) -> tuple[str, dict[str, Any]]:
        self._check_open()
        url = adapters_url(self.base_url, adapter_id)
        if self._ssl is not None and not url.startswith("https://"):
            raise ValueError("ssl_context 只能用于 HTTPS")
        return url, {
            "headers": self._headers,
            "verify": self._ssl or True,
            "trust_env": self._proxy is True,
            "proxy": self._proxy if isinstance(self._proxy, str) else None,
            "timeout": httpx.Timeout(self.limits.send_timeout, connect=self.limits.connect_timeout),
        }

    def _options(self, url: str) -> dict[str, Any]:
        options = dict(
            additional_headers=self._headers,
            proxy=self._proxy,
            open_timeout=self.limits.connect_timeout,
            close_timeout=self.limits.close_timeout,
            max_size=self.limits.max_message_bytes,
            max_queue=16,
        )
        if self._ssl is not None:
            if not url.startswith("wss://"):
                raise ValueError("ssl_context 只能用于 WSS")
            options["ssl"] = self._ssl
        return options


class AudioHarness(_Client):
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        headers: dict[str, str] | None = None,
        ssl_context: ssl.SSLContext | None = None,
        proxy: str | bool | None = True,
        limits: Limits | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            headers=headers,
            ssl_context=ssl_context,
            proxy=proxy,
            limits=limits,
        )
        self.transcriptions = _Transcriptions(self._connect, _Adapters(self))
        self.realtime = _ConnectResource(self._connect, False)
        self._sessions: set[RealtimeSession] = set()
        self._lock = threading.Lock()

    @contextmanager
    def _connect(
        self,
        model: str,
        transcription: bool,
        audio: AudioFormat,
        session: dict[str, Any] | None,
        extensions: bool,
        diagnostics: bool,
    ) -> Iterator[RealtimeSession]:
        self._check_open()
        url = connection_url(
            self.base_url, model, transcription, extensions, diagnostics
        )
        config = initial_config(model, transcription, audio, session)
        options = self._options(url)
        if url.startswith("wss://"):
            options["create_connection"] = _TLSClientConnection
        try:
            ws = sync_connect(url, **options)
        except Exception as exc:
            raise HandshakeError("WebSocket 建连失败") from exc
        connection = RealtimeSession(ws, audio, self.limits)
        try:
            with self._lock:
                self._check_open()
                self._sessions.add(connection)
            connection._start(config)
            self._check_open()
            yield connection
        finally:
            connection.close()
            with self._lock:
                self._sessions.discard(connection)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            sessions = tuple(self._sessions)
        for session in sessions:
            session.close()

    def __enter__(self) -> AudioHarness:
        self._check_open()
        return self

    def __exit__(self, *_args: Any) -> None:
        self.close()


class AsyncAudioHarness(_Client):
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        headers: dict[str, str] | None = None,
        ssl_context: ssl.SSLContext | None = None,
        proxy: str | bool | None = True,
        limits: Limits | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            headers=headers,
            ssl_context=ssl_context,
            proxy=proxy,
            limits=limits,
        )
        self.transcriptions = _Transcriptions(self._connect, _AsyncAdapters(self))
        self.realtime = _ConnectResource(self._connect, False)
        self._sessions: set[AsyncRealtimeSession] = set()

    @asynccontextmanager
    async def _connect(
        self,
        model: str,
        transcription: bool,
        audio: AudioFormat,
        session: dict[str, Any] | None,
        extensions: bool,
        diagnostics: bool,
    ) -> AsyncIterator[AsyncRealtimeSession]:
        self._check_open()
        url = connection_url(
            self.base_url, model, transcription, extensions, diagnostics
        )
        config = initial_config(model, transcription, audio, session)
        options = self._options(url)
        try:
            ws = await async_connect(url, **options)
        except Exception as exc:
            raise HandshakeError("WebSocket 建连失败") from exc
        connection = AsyncRealtimeSession(ws, audio, self.limits)
        try:
            self._check_open()
            self._sessions.add(connection)
            await connection._start(config)
            self._check_open()
            yield connection
        finally:
            await connection.close()
            self._sessions.discard(connection)

    async def close(self) -> None:
        self._closed = True
        await asyncio.gather(*(session.close() for session in tuple(self._sessions)))

    async def __aenter__(self) -> AsyncAudioHarness:
        self._check_open()
        return self

    async def __aexit__(self, *_args: Any) -> None:
        await self.close()

# aha-python

Audio Harness Python SDK，发行包名为 `aha-python`，导入名为 `aha`。

使用 Python 3.10 及以上版本。在 SDK 仓库根目录构建并安装本地 wheel：

```bash
python -m pip wheel . --no-deps -w dist
python -m pip install dist/aha_python-0.2.0a7-py3-none-any.whl
aha version
```

支持查询、上传、替换和卸载转写适配器，并对接 `/v1/realtime` WebSocket 和 `x_aha=v1`。一条连接只有一路输入。
不提供音频文件上传、文件转写、Jobs、Artifacts、gRPC 客户端或多 Stream。

## 自动发布

每次推送到 `main` 分支，GitHub Actions 会运行测试、通过 Poetry 构建 wheel 和 sdist，
并在构建成功后发布到 PyPI。发布前需同步更新 `pyproject.toml` 的 `version` 和
`src/aha/__init__.py` 的 `__version__`。PyPI 不允许覆盖已经上传的发行文件，重复发布会报错。

首次启用时，在 [PyPI 项目发布设置](https://pypi.org/manage/project/aha-python/settings/publishing/)
添加 GitHub Trusted Publisher，填写以下配置：

| 字段 | 值 |
| --- | --- |
| Owner | `MigoXV` |
| Repository name | `aha-python` |
| Workflow name | `publish.yml` |
| Environment name | `pypi` |

在 GitHub 仓库 Settings → Environments 中创建 `pypi` 环境，并将部署分支限制为 `main`。
完成后即可使用 OIDC 自动认证发布，无需配置 PyPI API Token。

## 查询转写适配器

```python
from aha import AudioHarness

with AudioHarness(base_url="https://audio.example/v1") as client:
    adapters = client.transcriptions.adapters.list()
    for adapter in adapters.data:
        print(adapter.id, adapter.description, adapter.details, adapter.config)
```

异步客户端使用 `await client.transcriptions.adapters.list()`。客户端调用
`GET /v1/audio/transcriptions/adapters`，复用鉴权头、TLS、代理和超时设置。
返回类型为 `aha.contracts.TranscriptionAdapterList`。当 `type` 为 `prompt_tuning` 时，
将所选条目的 `id` 传给转写会话的 `soft_prompt`。空列表表示当前实例没有可用适配器。
HTTP 请求失败抛出 `httpx.HTTPError`，响应格式错误抛出 `aha.errors.ProtocolError`。

## 管理转写适配器

支持动态管理的 Qwen-ASR 实例可以直接接收单张量 safetensors 文件。同步和异步客户端共用相同方法，异步调用时在每个方法前加 `await`。

```python
from pathlib import Path
from aha import AudioHarness

with AudioHarness(base_url="https://audio.example/v1") as client:
    adapters = client.transcriptions.adapters
    adapter = adapters.create(
        id="domain",
        file=Path("h60-p064/prompt.safetensors"),
        description="深度学习术语转写",
        details="覆盖 Transformer、LoRA 和 FlashAttention 等术语。\n适合技术分享与课程录音。",
    )
    print(adapter.id, adapter.config)
    updated = adapters.replace(adapter.id, file="WH03/prompt.safetensors")
    print(updated.id, updated.config)
    adapters.delete(adapter.id)
```

`file` 接受路径字符串、`Path`、`bytes` 或已打开的二进制文件。SDK 从当前位置读到末尾，调用方负责关闭自己打开的文件。上传会把整个小型权重文件读入内存。创建和替换返回 `TranscriptionAdapter`，删除成功返回 `None`。

查询、创建和替换返回的适配器都可读取 `description` 和 `details`。前者是用途摘要，
后者是支持换行的详细说明。响应省略字段时，SDK 返回 `None`。
上传 `details` 需要服务端支持，SDK 限制为 32 KiB（UTF-8）。
替换时，`description` 和 `details` 均可分别省略以保留原值，或传入空字符串清除。

`adapter.config` 的基类是 `aha.contracts.AdapterConfig`。SDK 按适配器的 `type` 选择配置子类。
软提示使用 `PromptTuningConfig`，通过 `adapter.config.num_virtual_tokens` 读取长度。
未识别类型的配置由 `AdapterConfig` 保留，可用 `adapter.config.model_dump()` 读取原有字段。

Qwen-ASR 使用 POST 创建，PUT 保留原 ID，DELETE 卸载。重复创建或容量已满时捕获 `httpx.HTTPStatusError` 并检查 `exc.response.status_code == 409`。满额时可原位替换，新增前需先卸载。已选用该 ID 的连接从下一句开始使用新权重。卸载后收到 `soft_prompt_unloaded` 时，请用 `session.update` 重选或清除软提示。

## 安装与分层

`aha.contracts` 提供共享的模型、验证器和编解码，导入它不会加载 `aha.client`。
`aha.contracts.json_codec` 提供 `encode_client_event`、`decode_client_event`、
`encode_server_event` 和 `decode_server_event`。JSON 中音频使用 Base64，Python 中使用
`bytes`。编解码保留显式的 `null`，例如关闭自动断句的 `turn_detection`。

SDK 兼容 OpenAI Python 2.50 起的 2.x 和 3.x，使用 Pydantic 2.12 及以上的 v2 版本。
WebSocket 客户端需要 websockets 15–17。`aha` 命令使用 Python 标准库解析参数。
SDK 不依赖服务端源码、NumPy、音频设备、Torch 或模型运行时。
导入不会建立连接或启动线程。同步和异步客户端分别使用原生同步和异步 WebSocket。

## 实时转写

```python
import asyncio
from aha import AsyncAudioHarness, AudioFormat

async def run(pcm_chunks):
    async with AsyncAudioHarness(base_url="http://localhost:8000") as client:
        async with client.transcriptions.connect(
            model="meeting-transcribe",  # 服务端已发布的工作流名称
            audio=AudioFormat.pcm16(sample_rate=16000),
            session={"audio": {"input": {"turn_detection": None}}},
        ) as session:
            async def feed():
                await session.send_audio(pcm_chunks)
                await session.input_audio_buffer.commit()

            sender = asyncio.create_task(feed())
            try:
                async for event in session.events():
                    if event.type == "conversation.item.input_audio_transcription.completed":
                        print(event.transcript)
                    elif event.type == "error":
                        print(event.error.code)
                    # 由应用的停止条件结束消费；主转写完成不等于说话人结果已齐。
            finally:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
```

支持命名软提示的引擎可通过 `session.audio.input.transcription.soft_prompt` 选择已加载的权重。
同步和异步客户端均可将以下配置传给 `connect(session=config, ...)`。

```python
config = {"audio": {"input": {"transcription": {
    "soft_prompt": "names",
    "extra": {"beam_size": 5, "custom_dictionary": ["张三", "李四"]},
    "prompt": "陈宁、MANAS",
}}}}
```

`prompt` 仅传递文本上下文。更新会话时，省略 `soft_prompt` 表示保持原选择，显式传入
`None` 表示清除选择。该字段需要引擎端支持。

`session.audio.input.transcription.extra` 是可选的 JSON 对象，可包含嵌套对象、数组和
`null`。SDK 保留该字段的层级及显式传入的 `None`，具体参数和更新语义由引擎定义。
上面的扩展参数仅作示例。

支持 AHA VAD 后处理的服务可在 `server_vad` 中接收结构化的 `post_processing` 配置。
同步会话可通过下面的方式设置，异步会话在调用前加 `await`。

```python
from aha.contracts import AhaServerVad, AhaVadPostProcessing

vad = AhaServerVad(
    type="server_vad",
    post_processing=AhaVadPostProcessing(
        smooth_window_size=5,
        speech_threshold=0.5,
        pad_start_frame=5,
        min_speech_frame=8,
        max_speech_frame=2_000,
        min_silence_frame=20,
    ),
)
session.session.update({"audio": {"input": {"turn_detection": vad.model_dump(exclude_unset=True)}}})
```

后处理字段均可省略。窗口、补音和时长字段为正整数帧数，FireRedVAD 的帧移为 10 ms。
`speech_threshold` 为 0 到 1 之间的概率阈值。最短语音帧数不能超过最长语音帧数。
OpenAI 标准字段 `prefix_padding_ms` 和 `silence_duration_ms` 继续使用毫秒。
实际断句行为由支持此配置的服务实现。

异步 `send_audio` 接受 bytes、同步或异步 bytes 迭代来源；同步版本接受 bytes 或同步来源。
默认音频为 PCM S16LE 单声道，支持 16/24 kHz，默认 24 kHz。SDK 合并碎块并按默认 20 ms 分块，
不做解码、重采样、静音填充或实时速度节流。来源取得数据的速度由应用控制。
来源跨块的半个样本会合并，最终仍有半个样本时报错，已发送音频不会自动撤销。
一次只运行一个 `send_audio`；不要同时调用低层 append 或在生产者尚未结束时 commit/clear。

`connect()` 等待 `session.created`、发送初始配置并等待 `session.updated` 后返回。
这两个事件仍然交付给用户。`session.update()` 等 JSON 命令返回客户端 event_id，
不表示服务端接受或执行完成；通过事件观察结果及关联错误。

同步用法相同，将 `AsyncAudioHarness` 换成 `AudioHarness`，使用 `with`、普通 `for`，不加 `await`。
连续发送和消费必须并行（同步使用调用方线程），避免输出积压。

### Opus 转写输入

接入支持 `audio/opus` 的服务时，使用 `AudioFormat.opus()` 建立 AHA 转写连接。
服务端需要在 `session.updated` 中确认该格式。格式在建立连接时选定。

```python
from aha import AudioFormat, AudioHarness

with AudioHarness(base_url="https://audio.example/v1") as client:
    with client.transcriptions.connect(
        model="qwen3-asr",
        audio=AudioFormat.opus(sample_rate=16000),
        session={"audio": {"input": {"turn_detection": None}}},
    ) as session:
        session.send_audio(opus_packets)
        session.input_audio_buffer.commit()
        for event in session.events():
            if event.type == "conversation.item.input_audio_transcription.completed":
                print(event.transcript)
                break
```

`sample_rate` 是服务端解码后的 PCM 采样率，支持 16 或 24 kHz。应用侧先编码为单声道
Opus。每个 `bytes` 是一个完整的原始包，省略 Ogg、WebM 或 RTP 封装。
包时长由编码器决定，单包最长 120 ms。同一连接可交替发送不同包时长，服务端按包解码。
`Limits.chunk_ms` 只影响 PCM 分块。SDK 保留 Opus 包边界，不解析或重编码音频。
`send_audio` 逐包发送，也可用 `input_audio_buffer.append(packet)` 发送单个包。
服务端确认 `audio/opus` 后，每个包直接作为一条 WebSocket 二进制消息发送。
服务端将该消息视为一次 `input_audio_buffer.append`，消息体只有原始 Opus 字节。
无需额外字段、事件头或 Base64。会话更新、提交和清空仍使用原有 JSON 事件。

Opus 会话的 `append(packet)` 和 `send({"type": "input_audio_buffer.append", "audio": packet})`
返回 `None`。每包按原始字节数检查 `max_message_bytes`，不生成 `event_id`。
显式传入事件 ID 或其他附加字段会报错。切换音频格式请重新建立连接。

[短录音示例](examples/opus_stream.py) 使用 PyAV 编码，默认每包 120 ms、目标码率 24 kbps、
16 kHz 单声道。只有运行示例才需要安装带 libopus 编码器的 PyAV。可通过 `--packet-ms` 调整
打包时长。实时采集时，较短的包能更早送达服务端，较长的包可减少发送次数。

```bash
python -m pip install av
AHA_BASE_URL=http://localhost:50052/v1 python examples/opus_stream.py sample.wav \
    --packet-ms 120 --bitrate 24000 --rate 16000
```

## 语音智能体与控制

`client.realtime.connect(model="voice-agent")` 连接已发布智能体。两类会话均提供以下方法，
实际适用范围沿用服务端，纯转写不支持的 Agent 操作仍返回业务错误：

| 方法 | 作用 |
| --- | --- |
| `session.session.update(config)` | 更新现有协议支持的 Session 字段 |
| `session.input_audio_buffer.append/commit/clear` | 输入 bytes、提交、清空 |
| `session.response.create/cancel` | 创建或取消回复 |
| `session.conversation.item.create/retrieve/delete/truncate` | 会话条目操作及已播放位置截断 |
| `session.tools.submit_output(call_id, output)` | 提交客户端工具结果 |
| `session.tools.respond_approval(approval_request_id, approved)` | 显式回答 MCP 审批 |
| `session.agent_backend.respond_approval/respond_question/cancel` | 后台 Agent 审批、问答与取消 |
| `session.send(event)` | 发送现有契约支持的模型或字典，音频字段使用 bytes |

服务端保留工具执行和审批决策权。SDK 不自动批准、重做工具或把取消当成副作用回滚。
TTS `response.output_audio.delta` 的 `delta` 是解码后的 PCM bytes；输出格式沿用服务端（24 kHz mono）。
应用负责播放器缓冲、清空和实际播放水位。取消使用 `response.cancel()`，同步已听内容使用
`conversation.item.truncate()`；现有 WS 不支持服务端播放缓冲 clear，SDK 不模拟该确认。

参考 [文本与 TTS 示例](examples/voice.py) 和 [内存 PCM 示例](examples/pcm_stream.py)：

```bash
AHA_BASE_URL=http://localhost:8000 AHA_MODEL=voice-agent python examples/voice.py
```

交互式客户端体验测试见 [SDK 客户端工作台](examples/sdk_client_demo/README.md)。
这是独立的 Poetry + React demo，浏览器采集麦克风，Python 桥接服务使用已安装的 `aha` wheel；
支持实时转写、文本对话、TTS 播放、审批和事件检查，不增加 SDK 主包的 Web 依赖。

审批回复示例（只在业务已作出明确决定后发送）：

```python
await session.agent_backend.respond_approval(
    request_id=event.request_id,
    approval_id=event.approval_id,
    approved=False,
)
```

## 结束、错误和资源边界

- `send_audio` 来源耗尽只表示字节已发送，不自动 commit/close。自动 VAD 和手动 commit 完全沿用服务端。
- `close()`／上下文退出释放连接、读取任务或线程，不保证待处理结果交付，不提供 `finish/drained`。
  当前 WS 没有全分支排空屏障，静默超时也不能证明处理完成。主转写之后仍可能有说话人结果。
- 一个会话只允许一个活动事件迭代器；事件不按文本内容去重，也不自动合并或改写 revision。
  已知事件的新增可选字段可从 `model_extra` 读取（严格 AHA 类型的 `model_dump()` 不包含它们），未知类型以 `UnknownEvent` 交付并保留 `.raw`。
- 服务端 `error` 是可恢复业务事件，消费者可继续读取。无效事件抛 `ProtocolError`，断线抛
  `ConnectionLost`（含 `last_event_id` 和 `outcome_unknown=True`）。不自动重连、重试或重放。
- 来源迭代和用户消费任务由调用方拥有，必须在自己的 `finally` 中取消／回收；SDK 拥有连接读取任务。

`Limits` 可配置连接、发送、关闭、消费者等待和队列预算：默认分别为 10、30、10、30 秒，
事件队列最多 256 条且原始事件累计不超过 8 MiB，单条网络消息最多 1 MiB，PCM 分块 20 ms。
WebSocket 内部缓冲另有 16 帧上限；事件反序列化对象也占内存，字节预算不是进程 RSS 上限。
消费者超时抛 `ConsumerBackpressure` 并中止连接，已入队事件交付后暴露错误；不默默丢弃它们。
这些是 SDK 本地预算，现有服务端没有输入确认／额度协商，不能据此声称服务端已接收或完成推理。

```python
from aha import AsyncAudioHarness, Limits
client = AsyncAudioHarness(
    base_url="https://audio.example/v1",
    api_key="由应用安全取得的凭证",
    limits=Limits(event_queue_count=128, consumer_timeout=5),
)
```

`base_url` 接受 HTTP(S)/WS(S)、根路径、`/v1` 或完整 `/v1/realtime`。
`api_key` 作为 Bearer header 发送，不能与自定义 Authorization 同时指定；应用当前由部署网关鉴权。
可传入 `headers`、`ssl_context` 和 `proxy`（默认尊重环境代理，`None` 禁用）；TLS 默认验证证书。
同一异步客户端及其会话只在创建和使用它们的事件循环内操作。

## 契约与验证

```bash
aha schema --direction client
aha schema --direction server
python -m pip install "pytest>=8.4,<9" "pytest-asyncio>=1.2,<2"
python -m pytest tests
```

Schema 描述 JSON 事件，JSON 中的音频使用 Base64。Opus 转写的二进制上行消息见上文。
服务端应使用 `aha.contracts` 的原有严格适配器，客户端宽容解析不会改变服务端验证规则。
测试使用本地 WebSocket 服务，不依赖模型或外部服务。

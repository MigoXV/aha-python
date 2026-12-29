"""用 PyAV 的 libopus 编码短录音，按包发送，并在结尾手动提交。"""

import argparse
import os
from collections.abc import Iterator
from itertools import chain

import av

from aha import AudioFormat, AudioHarness


def opus_packets(path: str, rate: int, bitrate: int, packet_ms: int) -> Iterator[bytes]:
    encoder = av.CodecContext.create("libopus", "w")
    encoder.sample_rate = rate
    encoder.layout = "mono"
    encoder.format = "s16"
    encoder.bit_rate = bitrate
    encoder.options = {"application": "voip", "frame_duration": str(packet_ms)}
    encoder.open()
    resampler = av.AudioResampler(
        format="s16", layout="mono", rate=rate, frame_size=encoder.frame_size
    )
    with av.open(path) as source:
        # 依次排空重采样器和编码器，保留结尾不足一包的语音。
        for frame in chain(source.decode(audio=0), [None]):
            for samples in resampler.resample(frame):
                for packet in encoder.encode(samples):
                    yield bytes(packet)
        for packet in encoder.encode(None):
            yield bytes(packet)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="短录音文件")
    parser.add_argument("--rate", type=int, choices=(16000, 24000), default=16000)
    parser.add_argument("--bitrate", type=int, default=24000, help="目标码率，单位 bit/s")
    parser.add_argument("--packet-ms", type=int, choices=(20, 40, 60, 80, 100, 120), default=120)
    args = parser.parse_args()
    with AudioHarness(
        base_url=os.environ["AHA_BASE_URL"], api_key=os.getenv("AHA_API_KEY")
    ) as client:
        with client.transcriptions.connect(
            model=os.getenv("AHA_MODEL", "qwen3-asr"),
            audio=AudioFormat.opus(args.rate),
            session={"audio": {"input": {"turn_detection": None}}},
        ) as session:
            session.send_audio(opus_packets(args.path, args.rate, args.bitrate, args.packet_ms))
            session.input_audio_buffer.commit()
            for event in session.events():
                if event.type == "conversation.item.input_audio_transcription.completed":
                    print(event.transcript)
                    return
                if event.type == "error" or event.type.endswith("transcription.failed"):
                    raise RuntimeError(event.error)


if __name__ == "__main__":
    main()

import math
import struct
import wave
from pathlib import Path

from app.asr import LONG_MODEL, SHORT_MODEL
from app.config import Settings
from app.schemas import Sentence, Transcript


def settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "dashscope_api_key": "test-key",
        "dashscope_api_base": "https://workspace.example.test/api/v1",
        "asr_short_model": SHORT_MODEL,
        "asr_long_model": LONG_MODEL,
        "short_audio_max_seconds": 300,
        "summary_model": "qwen-plus",
        "app_shared_token": "",
        "data_dir": tmp_path,
        "object_storage_endpoint": "",
        "object_storage_bucket": "",
        "object_storage_access_key_id": "",
        "object_storage_access_key_secret": "",
        "object_storage_public_base_url": "",
        "filetrans_poll_interval_seconds": 0,
        "filetrans_poll_timeout_seconds": 30,
    }
    values.update(overrides)
    return Settings(**values)


def write_stereo_tone(path: Path, seconds: float = 1.0, rate: int = 16000) -> None:
    frames = int(seconds * rate)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        payload = bytearray()
        for index in range(frames):
            left = int(8000 * math.sin(2 * math.pi * 440 * index / rate))
            right = int(4000 * math.sin(2 * math.pi * 660 * index / rate))
            payload += struct.pack("<hh", left, right)
        handle.writeframes(payload)


def sample_transcript() -> Transcript:
    return Transcript(
        text="我们周五发布。好的。",
        sentences=[
            Sentence(index=1, speaker_id=0, begin_ms=0, end_ms=1200, text="我们周五发布。"),
            Sentence(index=2, speaker_id=1, begin_ms=1400, end_ms=2000, text="好的。"),
        ],
    )

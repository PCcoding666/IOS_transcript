"""Downmix recordings to mono before speaker diarization.

Bailian diarization supports mono audio only. Voice Memos files are often
stereo AAC in an m4a container. v1 always re-encodes the submitted file to
16 kHz mono AAC (.m4a) with ffmpeg before calling ASR, including files that
are already mono, so the model receives a known-mono file.

ffmpeg arguments are a list (no shell). `-ac 1` is the downmix.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.asr import MONO_FORMAT, MONO_SAMPLE_RATE_HZ
from app.errors import AudioPreprocessError, InvalidAudio

ALLOWED_EXTENSIONS = frozenset(
    {
        "",
        "m4a",
        "mp3",
        "wav",
        "caf",
        "aac",
        "mp4",
        "mov",
        "m4v",
        "flac",
        "ogg",
        "opus",
        "amr",
        "aiff",
        "aif",
        "wma",
        "webm",
        "mpeg",
        "mpg",
        "avi",
        "mkv",
        "3gp",
    }
)


@dataclass(frozen=True)
class AudioInfo:
    duration_seconds: float
    channels: int | None
    sample_rate: int | None


def ffmpeg_mono_command(ffmpeg: str, source: Path, destination: Path) -> list[str]:
    return [
        ffmpeg,
        "-y",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(MONO_SAMPLE_RATE_HZ),
        "-c:a",
        "aac",
        "-b:a",
        "64k",
        str(destination),
    ]


def assert_supported_filename(filename: str) -> None:
    suffix = Path(filename).suffix.lower().lstrip(".")
    if suffix not in ALLOWED_EXTENSIONS:
        raise InvalidAudio("不支持的文件类型。请导入语音备忘录导出的 m4a 或其他音频文件。")


def probe_audio(source: Path, ffprobe: str | None = None) -> AudioInfo:
    binary = ffprobe or shutil.which("ffprobe")
    if not binary:
        raise AudioPreprocessError("服务器未安装 ffprobe。请安装 ffmpeg 后再转写。")
    command = [
        binary,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-show_entries",
        "stream=codec_type,channels,sample_rate,duration",
        "-of",
        "json",
        str(source),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        raise InvalidAudio("无法读取音频。请确认这是语音备忘录导出的录音文件。")
    try:
        payload = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise InvalidAudio("无法解析音频信息。") from exc
    streams = payload.get("streams") or []
    audio_streams = [item for item in streams if item.get("codec_type") == "audio"]
    if not audio_streams:
        raise InvalidAudio("文件里没有音频轨道。")
    stream = audio_streams[0]
    duration = _float_or_none(stream.get("duration"))
    if duration is None:
        duration = _float_or_none((payload.get("format") or {}).get("duration"))
    if duration is None:
        raise InvalidAudio("无法读取音频时长。")
    channels = stream.get("channels")
    sample_rate = stream.get("sample_rate")
    return AudioInfo(
        duration_seconds=float(duration),
        channels=int(channels) if channels is not None else None,
        sample_rate=int(sample_rate) if sample_rate else None,
    )


def downmix_to_mono(source: Path, destination: Path, ffmpeg: str | None = None) -> None:
    binary = ffmpeg or shutil.which("ffmpeg")
    if not binary:
        raise AudioPreprocessError("服务器未安装 ffmpeg。转写前需要把音频混成单声道。")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.suffix.lower() != f".{MONO_FORMAT}":
        raise AudioPreprocessError("单声道输出必须是 .m4a。")
    command = ffmpeg_mono_command(binary, source, destination)
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0 or not destination.is_file() or destination.stat().st_size == 0:
        detail = (completed.stderr or "").strip().splitlines()
        tail = detail[-1] if detail else "ffmpeg 失败"
        raise AudioPreprocessError(f"音频转成单声道失败：{tail[:300]}")


def _float_or_none(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number

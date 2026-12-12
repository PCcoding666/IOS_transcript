"""Request shaping for Bailian non-realtime ASR.

Docs:
- https://help.aliyun.com/zh/model-studio/asr-model
- https://help.aliyun.com/zh/model-studio/non-realtime-speech-recognition-user-guide
- https://help.aliyun.com/zh/model-studio/improve-asr-accuracy

Short recordings (≤5 min) use qwen-audio-3.1-asr-flash with
speaker_diarization_enabled. Longer recordings use
qwen-audio-3.1-asr-flash-filetrans with diarization_enabled and a public URL.
qwen-audio-3.1-asr-flash-message is for short real-time voice messages and is
not used.

Instant hotwords, when present, are parameters.vocabulary: an object of
text to weight. An empty list omits that field. vocabulary_id is not used.

Speaker diarization accepts mono audio only. Callers downmix before building
these requests. This module does not upload audio and does not call the summary
model.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from enum import Enum

from app.errors import (
    AsrError,
    AudioTooLong,
    ConfigError,
    InvalidAudio,
    InvalidHotwords,
    NoSpeech,
    indicates_no_speech,
)
from app.schemas import Sentence, Transcript

SHORT_MODEL = "qwen-audio-3.1-asr-flash"
LONG_MODEL = "qwen-audio-3.1-asr-flash-filetrans"
DISALLOWED_MODELS = frozenset({"qwen-audio-3.1-asr-flash-message"})

SHORT_MAX_SECONDS = 300.0
FILETRANS_MAX_SECONDS = 12 * 60 * 60
DIARIZATION_SUGGESTED_MAX_SECONDS = 2 * 60 * 60

MONO_SAMPLE_RATE_HZ = 16000
MONO_FORMAT = "m4a"
MONO_MIME = "audio/mp4"

DIARIZATION_WARNING = (
    "说话人分离建议音频不超过 2 小时。本次仍会提交长音频转写，但可能失败或超时。"
)

DEFAULT_HOTWORD_WEIGHT = 4
MAX_HOTWORDS = 2000
MAX_SUPER_HOTWORDS = 50
SUPER_HOTWORD_WEIGHT = 50
HOTWORD_WEIGHTS = frozenset({1, 2, 3, 4, 5, SUPER_HOTWORD_WEIGHT})
MAX_NON_ASCII_HOTWORD_CHARS = 15
MAX_ASCII_HOTWORD_SEGMENTS = 7
MAX_HOTWORDS_JSON_CHARS = 2_000_000


class AsrRoute(str, Enum):
    FLASH = "flash"
    FILETRANS = "filetrans"


def assert_model_allowed(model: str) -> str:
    if model in DISALLOWED_MODELS or model.endswith("-message"):
        raise ConfigError(
            "v1 不使用 qwen-audio-3.1-asr-flash-message。"
            "短音频请用 qwen-audio-3.1-asr-flash，长音频请用 "
            "qwen-audio-3.1-asr-flash-filetrans。"
        )
    if model not in {SHORT_MODEL, LONG_MODEL}:
        raise ConfigError(
            "v1 只使用 qwen-audio-3.1-asr-flash 和 qwen-audio-3.1-asr-flash-filetrans。"
        )
    return model


def select_route(duration_seconds: float) -> AsrRoute:
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise InvalidAudio("无法读取有效音频时长。请确认文件是录音，且服务器已安装 ffmpeg。")
    if duration_seconds <= SHORT_MAX_SECONDS:
        return AsrRoute.FLASH
    if duration_seconds <= FILETRANS_MAX_SECONDS:
        return AsrRoute.FILETRANS
    raise AudioTooLong("音频超过 12 小时，超出 qwen-audio-3.1-asr-flash-filetrans 的限制。")


def diarization_warning_for(duration_seconds: float, route: AsrRoute) -> str | None:
    if route is AsrRoute.FILETRANS and duration_seconds > DIARIZATION_SUGGESTED_MAX_SECONDS:
        return DIARIZATION_WARNING
    return None


@dataclass(frozen=True)
class Hotword:
    text: str
    weight: int = DEFAULT_HOTWORD_WEIGHT


def parse_hotwords_field(raw: str | None) -> list[Hotword]:
    """Parse the multipart `hotwords` field. Blank means no instant hotwords."""

    if raw is None:
        return []
    if not isinstance(raw, str):
        raise InvalidHotwords("热词格式无效。")
    if not raw.strip():
        return []
    if len(raw) > MAX_HOTWORDS_JSON_CHARS:
        raise InvalidHotwords("热词列表过大。")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InvalidHotwords("热词格式无效。") from exc
    if payload is None:
        return []
    return normalize_hotwords(payload)


def normalize_hotwords(hotwords: list | None) -> list[Hotword]:
    """Validate instant hotwords. Duplicate text keeps the later weight."""

    if not hotwords:
        return []
    if not isinstance(hotwords, list):
        raise InvalidHotwords("热词需要是列表。")
    ordered: dict[str, Hotword] = {}
    for item in hotwords:
        word = _parse_hotword(item)
        ordered[word.text] = word
    words = list(ordered.values())
    if len(words) > MAX_HOTWORDS:
        raise InvalidHotwords("热词最多 2000 个。")
    super_count = sum(1 for word in words if word.weight == SUPER_HOTWORD_WEIGHT)
    if super_count > MAX_SUPER_HOTWORDS:
        raise InvalidHotwords("超级热词最多 50 个。")
    return words


def vocabulary_parameters(hotwords: list | None) -> dict[str, int] | None:
    """Bailian parameters.vocabulary, or None when the list is empty."""

    words = normalize_hotwords(hotwords)
    if not words:
        return None
    return {word.text: word.weight for word in words}


def _parse_hotword(item: object) -> Hotword:
    if isinstance(item, Hotword):
        return Hotword(_validate_hotword_text(item.text), _parse_weight(item.weight))
    if isinstance(item, str):
        return Hotword(_validate_hotword_text(item), DEFAULT_HOTWORD_WEIGHT)
    if isinstance(item, dict):
        raw_text = item.get("text")
        if not isinstance(raw_text, str):
            raise InvalidHotwords("热词格式无效。")
        if "weight" in item:
            weight = _parse_weight(item.get("weight"))
        else:
            weight = DEFAULT_HOTWORD_WEIGHT
        return Hotword(_validate_hotword_text(raw_text), weight)
    raise InvalidHotwords("热词格式无效。")


def _parse_weight(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidHotwords("热词权重只能是 1 到 5，或 50。")
    if isinstance(value, float) and not value.is_integer():
        raise InvalidHotwords("热词权重只能是 1 到 5，或 50。")
    weight = int(value)
    if weight not in HOTWORD_WEIGHTS:
        raise InvalidHotwords("热词权重只能是 1 到 5，或 50。")
    return weight


def _validate_hotword_text(text: str) -> str:
    cleaned = text.strip()
    if not cleaned:
        raise InvalidHotwords("热词不能为空。")
    if any(ord(char) < 32 or ord(char) == 127 for char in cleaned):
        raise InvalidHotwords("热词不能包含控制字符。")
    if cleaned.isascii():
        if len(cleaned.split()) > MAX_ASCII_HOTWORD_SEGMENTS:
            raise InvalidHotwords(f"热词「{_preview(cleaned)}」不能超过 7 段。")
    elif len(cleaned) > MAX_NON_ASCII_HOTWORD_CHARS:
        raise InvalidHotwords(f"热词「{_preview(cleaned)}」不能超过 15 个字符。")
    return cleaned


def _preview(text: str) -> str:
    if len(text) <= 20:
        return text
    return text[:20] + "…"


def _with_vocabulary(parameters: dict, hotwords: list | None) -> dict:
    vocabulary = vocabulary_parameters(hotwords)
    if vocabulary is None:
        return parameters
    parameters["vocabulary"] = vocabulary
    return parameters


def build_flash_request(
    *,
    data: str,
    sample_rate: int = MONO_SAMPLE_RATE_HZ,
    hotwords: list | None = None,
) -> dict:
    """Synchronous multimodal-generation body for a mono clip of at most 5 minutes.

    `data` is a public URL or a Base64 data URI. m4a uses audio/mp4.
    """

    model = assert_model_allowed(SHORT_MODEL)
    if not data or data.startswith("file:"):
        raise AsrError("短音频需要公网 URL 或 Base64 Data URI，不能传本地路径。")
    return {
        "model": model,
        "input": {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_audio",
                            "input_audio": {"data": data},
                        }
                    ],
                }
            ]
        },
        "parameters": _with_vocabulary(
            {
                "format": MONO_FORMAT,
                "sample_rate": str(sample_rate),
                "speaker_diarization_enabled": True,
            },
            hotwords,
        ),
    }


def build_filetrans_request(*, file_url: str, hotwords: list | None = None) -> dict:
    """Async file-transcription body. Audio must already be mono and publicly readable."""

    model = assert_model_allowed(LONG_MODEL)
    if not file_url.startswith("https://") and not file_url.startswith("http://"):
        raise AsrError("长音频 filetrans 需要公网 HTTP(S) URL，不能使用 Base64 或本地路径。")
    if file_url.startswith("data:"):
        raise AsrError("长音频 filetrans 不能使用 Data URI。")
    return {
        "model": model,
        "input": {"file_urls": [file_url]},
        "parameters": _with_vocabulary({"diarization_enabled": True}, hotwords),
    }


def flash_headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-DashScope-SSE": "disable",
    }


def filetrans_submit_headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-DashScope-Async": "enable",
    }


def authorized_headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def parse_flash_response(payload: dict) -> Transcript:
    if payload.get("code") and not payload.get("output"):
        if indicates_no_speech(payload.get("code"), payload.get("message")):
            raise NoSpeech(str(payload.get("message") or payload.get("code")))
        raise AsrError(str(payload.get("message") or payload.get("code")))
    output = payload.get("output") or {}
    if not output:
        raise AsrError("短音频识别没有返回 output。")
    raw_sentences = output.get("sentences")
    if not raw_sentences and isinstance(output.get("sentence"), dict):
        raw_sentences = [output["sentence"]]
    sentences: list[Sentence] = []
    for fallback_index, sentence in enumerate(raw_sentences or [], start=1):
        if sentence.get("sentence_end") is False:
            continue
        sentences.append(_sentence_from_asr(sentence, fallback_index))
    text = str(output.get("text") or "").strip()
    if not text and sentences:
        text = "\n".join(item.text for item in sentences if item.text)
    return Transcript(text=text, sentences=sentences)


def parse_filetrans_document(document: dict) -> Transcript:
    sentences: list[Sentence] = []
    channel_texts: list[str] = []
    index = 1
    for channel in document.get("transcripts") or []:
        channel_text = str(channel.get("text") or "").strip()
        if channel_text:
            channel_texts.append(channel_text)
        for sentence in channel.get("sentences") or []:
            sentences.append(_sentence_from_asr(sentence, index))
            index += 1
    if sentences:
        text = "\n".join(item.text for item in sentences if item.text)
    else:
        text = "\n".join(channel_texts)
    return Transcript(text=text, sentences=sentences)


def _sentence_from_asr(sentence: dict, fallback_index: int) -> Sentence:
    speaker = sentence.get("speaker_id")
    speaker_id = int(speaker) if speaker is not None else None
    return Sentence(
        index=int(sentence.get("sentence_id") or fallback_index),
        speaker_id=speaker_id,
        begin_ms=int(sentence.get("begin_time") or 0),
        end_ms=int(sentence.get("end_time") or 0),
        text=str(sentence.get("text") or "").strip(),
    )

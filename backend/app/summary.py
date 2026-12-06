"""Summarize a finished transcript with a text model.

The summary request contains transcript text only. Audio is transcribed once
and is not sent again.
"""

from __future__ import annotations

from app.errors import ConfigError, SummaryError
from app.schemas import Transcript

SUMMARY_SYSTEM_PROMPT = (
    "你是会议和语音备忘录的整理助手。请只根据用户给出的转写文本，用与转写相同的语言，"
    "写出简洁摘要。包含：要点（条目）和结论。不要编造转写里没有的事实，不要提及音频文件、"
    "URL 或模型名称。如果转写里有说话人标记，摘要里可以保留是谁提出的观点。"
)


def render_transcript_for_summary(transcript: Transcript) -> str:
    if transcript.sentences:
        lines: list[str] = []
        for sentence in transcript.sentences:
            text = sentence.text.strip()
            if not text:
                continue
            if sentence.speaker_id is None:
                lines.append(text)
            else:
                lines.append(f"[说话人 {sentence.speaker_id + 1}] {text}")
        rendered = "\n".join(lines).strip()
        if rendered:
            return rendered
    return transcript.text.strip()


def assert_summary_model(model: str) -> str:
    name = model.strip()
    lowered = name.lower()
    if not name or "asr" in lowered or "audio" in lowered:
        raise ConfigError("摘要必须使用文本模型，不能把音频模型用于总结。")
    return name


_AUDIO_STRUCTURE_KEYS = frozenset(
    {
        "input_audio",
        "file_urls",
        "speaker_diarization_enabled",
        "diarization_enabled",
    }
)
# Message text and text parts are the transcript. Words inside them are not uploads.
_OPAQUE_TEXT_KEYS = frozenset({"content", "text"})


def assert_text_only_summary_request(body: dict) -> None:
    """Reject audio-bearing fields. Transcript strings may mention those field names."""

    if _contains_audio_structure(body):
        raise SummaryError("摘要请求只能包含转写文本，不能再次上传音频。")


def _contains_audio_structure(node: object) -> bool:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _AUDIO_STRUCTURE_KEYS:
                return True
            if key == "type" and value == "input_audio":
                return True
            if key in _OPAQUE_TEXT_KEYS and isinstance(value, str):
                continue
            if _contains_audio_structure(value):
                return True
        return False
    if isinstance(node, list):
        return any(_contains_audio_structure(item) for item in node)
    if isinstance(node, str) and node.startswith("data:audio"):
        return True
    return False


def build_summary_request(*, transcript_text: str, model: str) -> dict:
    text_model = assert_summary_model(model)
    text = transcript_text.strip()
    if not text:
        raise SummaryError("没有可摘要的转写文本。")
    body = {
        "model": text_model,
        "input": {
            "messages": [
                {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ]
        },
        "parameters": {"result_format": "message"},
    }
    assert_text_only_summary_request(body)
    return body


def extract_summary_text(payload: dict) -> str:
    if payload.get("code") and not payload.get("output"):
        raise SummaryError(str(payload.get("message") or payload.get("code")))
    output = payload.get("output") or {}
    choices = output.get("choices") or payload.get("choices") or []
    if choices:
        message = choices[0].get("message") or {}
        content = message.get("content")
        text = _content_to_text(content)
        if text:
            return text
    for key in ("text",):
        if output.get(key):
            return str(output[key]).strip()
    raise SummaryError("文本模型没有返回摘要。")


def _content_to_text(content: object) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if item.get("text"):
                    parts.append(str(item["text"]))
                elif item.get("content"):
                    parts.append(str(item["content"]))
        return "\n".join(part.strip() for part in parts if part and part.strip())
    return ""

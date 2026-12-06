import json

import pytest

from app.errors import ConfigError, SummaryError
from app.schemas import Sentence, Transcript
from app.summary import (
    assert_text_only_summary_request,
    build_summary_request,
    extract_summary_text,
    render_transcript_for_summary,
)


def test_summary_request_contains_transcript_text_only():
    rendered = "[说话人 1] 周五发布\n[说话人 2] 好"
    body = build_summary_request(transcript_text=rendered, model="qwen-plus")

    assert body["model"] == "qwen-plus"
    assert body["parameters"]["result_format"] == "message"
    assert body["input"]["messages"][0]["role"] == "system"
    assert body["input"]["messages"][1] == {"role": "user", "content": rendered}
    blob = json.dumps(body)
    assert "input_audio" not in blob
    assert "file_urls" not in blob
    assert "data:audio" not in blob
    assert "base64" not in blob
    assert_text_only_summary_request(body)


def test_summary_renderer_labels_speakers_from_transcript():
    transcript = Transcript(
        text="ignored when sentences exist",
        sentences=[
            Sentence(index=1, speaker_id=0, begin_ms=0, end_ms=1, text="你好"),
            Sentence(index=2, speaker_id=1, begin_ms=2, end_ms=3, text="在的"),
        ],
    )
    assert render_transcript_for_summary(transcript) == "[说话人 1] 你好\n[说话人 2] 在的"


def test_summary_rejects_audio_models_and_audio_payloads():
    with pytest.raises(ConfigError):
        build_summary_request(transcript_text="你好", model="qwen-audio-3.1-asr-flash")
    with pytest.raises(SummaryError):
        assert_text_only_summary_request(
            {"input": {"messages": [{"content": [{"type": "input_audio"}]}]}}
        )
    with pytest.raises(SummaryError):
        assert_text_only_summary_request(
            {"input": {"messages": [{"role": "user", "content": "你好"}], "file_urls": ["https://example.test/a.m4a"]}}
        )
    with pytest.raises(SummaryError):
        assert_text_only_summary_request(
            {"parameters": {"diarization_enabled": True}, "input": {"messages": [{"content": "你好"}]}}
        )
    with pytest.raises(SummaryError):
        assert_text_only_summary_request(
            {"clip": "data:audio/mp4;base64,YQ==", "input": {"messages": [{"content": "你好"}]}}
        )


def test_summary_allows_api_words_inside_the_transcript():
    transcript = "我们讨论了 input_audio、file_urls、data:audio/mp4 和 diarization_enabled。"
    body = build_summary_request(transcript_text=transcript, model="qwen-plus")
    assert body["input"]["messages"][1]["content"] == transcript
    assert_text_only_summary_request(body)


def test_extract_summary_text_from_message_format():
    text = extract_summary_text(
        {
            "output": {
                "choices": [
                    {"message": {"role": "assistant", "content": "要点：一件事。\n结论：完成。"}}
                ]
            }
        }
    )
    assert text.startswith("要点")

import pytest

from app.asr import (
    DIARIZATION_WARNING,
    FILETRANS_MAX_SECONDS,
    LONG_MODEL,
    SHORT_MAX_SECONDS,
    SHORT_MODEL,
    AsrRoute,
    assert_model_allowed,
    build_filetrans_request,
    build_flash_request,
    diarization_warning_for,
    filetrans_submit_headers,
    flash_headers,
    parse_filetrans_document,
    parse_flash_response,
    select_route,
)
from app.errors import NO_SPEECH_UPSTREAM, AsrError, AudioTooLong, ConfigError, InvalidAudio, NoSpeech


@pytest.mark.parametrize(
    ("duration", "route"),
    [
        (0.1, AsrRoute.FLASH),
        (299.9, AsrRoute.FLASH),
        (SHORT_MAX_SECONDS, AsrRoute.FLASH),
        (SHORT_MAX_SECONDS + 0.01, AsrRoute.FILETRANS),
        (3600, AsrRoute.FILETRANS),
        (FILETRANS_MAX_SECONDS, AsrRoute.FILETRANS),
    ],
)
def test_model_route_follows_duration(duration, route):
    assert select_route(duration) is route


@pytest.mark.parametrize("duration", [0, -1, float("nan"), float("inf")])
def test_invalid_duration_is_rejected(duration):
    with pytest.raises(InvalidAudio):
        select_route(duration)


def test_over_twelve_hours_is_rejected():
    with pytest.raises(AudioTooLong):
        select_route(FILETRANS_MAX_SECONDS + 0.1)


def test_flash_request_enables_speaker_diarization_for_m4a():
    body = build_flash_request(data="data:audio/mp4;base64,YQ==")

    assert body["model"] == SHORT_MODEL
    assert body["model"] != "qwen-audio-3.1-asr-flash-message"
    content = body["input"]["messages"][0]["content"][0]
    assert content["type"] == "input_audio"
    assert content["input_audio"]["data"].startswith("data:audio/mp4;base64,")
    assert body["parameters"]["format"] == "m4a"
    assert body["parameters"]["sample_rate"] == "16000"
    assert body["parameters"]["speaker_diarization_enabled"] is True
    assert "diarization_enabled" not in body["parameters"]
    assert "file_urls" not in body["input"]


def test_flash_request_accepts_public_url():
    body = build_flash_request(data="https://example.test/clip.m4a")
    assert body["input"]["messages"][0]["content"][0]["input_audio"]["data"].startswith("https://")


def test_filetrans_request_uses_public_url_and_diarization_flag():
    body = build_filetrans_request(file_url="https://example.test/long.m4a")

    assert body["model"] == LONG_MODEL
    assert body["input"]["file_urls"] == ["https://example.test/long.m4a"]
    assert body["parameters"] == {"diarization_enabled": True}
    assert "speaker_diarization_enabled" not in body["parameters"]
    assert "messages" not in body["input"]


@pytest.mark.parametrize(
    "file_url",
    ["data:audio/mp4;base64,YQ==", "/tmp/note.m4a", "file:///tmp/note.m4a", "oss://bucket/note.m4a"],
)
def test_filetrans_rejects_non_public_audio(file_url):
    with pytest.raises(AsrError):
        build_filetrans_request(file_url=file_url)


def test_message_model_is_rejected():
    with pytest.raises(ConfigError):
        assert_model_allowed("qwen-audio-3.1-asr-flash-message")


def test_headers_do_not_put_the_key_in_a_body_field():
    headers = flash_headers("test-key")
    assert headers["Authorization"] == "Bearer test-key"
    assert headers["X-DashScope-SSE"] == "disable"
    submit = filetrans_submit_headers("test-key")
    assert submit["X-DashScope-Async"] == "enable"
    assert "test-key" not in str(build_flash_request(data="https://example.test/a.m4a"))


def test_diarization_warning_starts_after_two_hours():
    assert diarization_warning_for(2 * 60 * 60, AsrRoute.FILETRANS) is None
    assert diarization_warning_for((2 * 60 * 60) + 1, AsrRoute.FILETRANS) == DIARIZATION_WARNING
    assert diarization_warning_for(10, AsrRoute.FLASH) is None


def test_parse_flash_diarized_sentences():
    transcript = parse_flash_response(
        {
            "output": {
                "text": "你好。收到。",
                "sentences": [
                    {
                        "sentence_id": 1,
                        "begin_time": 0,
                        "end_time": 800,
                        "text": "你好。",
                        "speaker_id": 0,
                        "sentence_end": True,
                    },
                    {
                        "sentence_id": 2,
                        "begin_time": 900,
                        "end_time": 1400,
                        "text": "收到。",
                        "speaker_id": 1,
                        "sentence_end": True,
                    },
                ],
            }
        }
    )
    assert [item.speaker_id for item in transcript.sentences] == [0, 1]
    assert transcript.sentences[1].text == "收到。"


def test_parse_flash_no_speech_is_distinct_from_an_empty_transcript_and_a_real_error():
    with pytest.raises(NoSpeech) as quiet:
        parse_flash_response({"code": "CLIENT_ERROR", "message": NO_SPEECH_UPSTREAM})
    assert quiet.value.code == "no_speech"

    with pytest.raises(AsrError) as failed:
        parse_flash_response({"code": "InvalidParameter", "message": "参数错误"})
    assert not isinstance(failed.value, NoSpeech)

    empty = parse_flash_response({"output": {"text": "", "sentences": []}})
    assert empty.text == ""
    assert empty.sentences == []


def test_parse_filetrans_document_reads_speaker_ids():
    transcript = parse_filetrans_document(
        {
            "transcripts": [
                {
                    "text": "全文",
                    "sentences": [
                        {
                            "sentence_id": 1,
                            "begin_time": 10,
                            "end_time": 20,
                            "text": "第一句",
                            "speaker_id": 0,
                        }
                    ],
                }
            ]
        }
    )
    assert transcript.sentences[0].speaker_id == 0
    assert transcript.sentences[0].begin_ms == 10
    assert transcript.text == "第一句"

import json

import httpx
import pytest

from app.asr import LONG_MODEL, SHORT_MODEL, build_filetrans_request, build_flash_request
from app.clients import DashScopeAsrClient, DashScopeSummarizer
from app.errors import NO_SPEECH_MESSAGE, NO_SPEECH_UPSTREAM, AsrError, NoSpeech
from app.summary import build_summary_request
from tests.support import settings


def test_dashscope_short_call_shape(tmp_path):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "output": {
                    "text": "你好",
                    "sentences": [
                        {
                            "sentence_id": 1,
                            "begin_time": 0,
                            "end_time": 500,
                            "text": "你好",
                            "speaker_id": 0,
                            "sentence_end": True,
                        }
                    ],
                }
            },
        )

    client = DashScopeAsrClient(settings(tmp_path), httpx.Client(transport=httpx.MockTransport(handler)))
    body = build_flash_request(data="data:audio/mp4;base64,YQ==")
    transcript = client.transcribe_short(body)

    request = seen[0]
    assert request.url.path.endswith("/services/aigc/multimodal-generation/generation")
    assert request.headers["authorization"] == "Bearer test-key"
    assert request.headers["x-dashscope-sse"] == "disable"
    sent = json.loads(request.content)
    assert sent["model"] == SHORT_MODEL
    assert sent["parameters"]["speaker_diarization_enabled"] is True
    assert "test-key" not in request.content.decode()
    assert transcript.sentences[0].speaker_id == 0


def test_dashscope_filetrans_polls_and_downloads_result_without_api_key(tmp_path):
    seen = []
    polls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/transcription"):
            return httpx.Response(200, json={"output": {"task_id": "task-1", "task_status": "PENDING"}})
        if request.url.path.endswith("/tasks/task-1"):
            polls["count"] += 1
            if polls["count"] == 1:
                return httpx.Response(200, json={"output": {"task_status": "PENDING"}})
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_status": "SUCCEEDED",
                        "results": [
                            {
                                "subtask_status": "SUCCEEDED",
                                "transcription_url": "https://results.example.test/out.json",
                            }
                        ],
                    }
                },
            )
        assert request.url.host == "results.example.test"
        return httpx.Response(
            200,
            json={
                "transcripts": [
                    {
                        "sentences": [
                            {
                                "sentence_id": 1,
                                "begin_time": 0,
                                "end_time": 10,
                                "text": "长录音",
                                "speaker_id": 1,
                            }
                        ]
                    }
                ]
            },
        )

    client = DashScopeAsrClient(
        settings(tmp_path),
        httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _seconds: None,
    )
    transcript = client.transcribe_long(build_filetrans_request(file_url="https://example.test/long.m4a"))

    assert transcript.text == "长录音"
    assert transcript.sentences[0].speaker_id == 1
    submit = seen[0]
    assert submit.headers["x-dashscope-async"] == "enable"
    assert json.loads(submit.content)["model"] == LONG_MODEL
    result_get = seen[-1]
    assert "authorization" not in result_get.headers
    assert any(item.headers.get("authorization") == "Bearer test-key" for item in seen[:-1])


def test_summary_http_call_posts_text_to_the_text_generation_api(tmp_path):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"output": {"choices": [{"message": {"content": "要点：一件事。"}}]}},
        )

    summarizer = DashScopeSummarizer(settings(tmp_path), httpx.Client(transport=httpx.MockTransport(handler)))
    text = summarizer.summarize(build_summary_request(transcript_text="[说话人 1] 你好", model="qwen-plus"))

    request = seen[0]
    assert request.url.path.endswith("/services/aigc/text-generation/generation")
    body = json.loads(request.content)
    assert body["model"] == "qwen-plus"
    assert body["input"]["messages"][1]["content"] == "[说话人 1] 你好"
    assert "input_audio" not in request.content.decode()
    assert "file_urls" not in request.content.decode()
    assert text == "要点：一件事。"


def test_short_audio_without_speech_is_not_an_asr_failure(tmp_path):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"code": "CLIENT_ERROR", "message": NO_SPEECH_UPSTREAM},
        )

    client = DashScopeAsrClient(settings(tmp_path), httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(NoSpeech) as caught:
        client.transcribe_short(build_flash_request(data="data:audio/mp4;base64,YQ=="))
    assert caught.value.code == "no_speech"
    assert caught.value.message == NO_SPEECH_MESSAGE
    assert caught.value.upstream == NO_SPEECH_UPSTREAM


def test_other_short_audio_client_error_stays_a_failure(tmp_path):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"code": "CLIENT_ERROR", "message": "InvalidParameter"})

    client = DashScopeAsrClient(settings(tmp_path), httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(AsrError) as caught:
        client.transcribe_short(build_flash_request(data="data:audio/mp4;base64,YQ=="))
    assert not isinstance(caught.value, NoSpeech)
    assert caught.value.message == "InvalidParameter"
    assert caught.value.code == "asr"


def test_filetrans_task_without_speech_is_not_an_asr_failure(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/transcription"):
            return httpx.Response(200, json={"output": {"task_id": "task-quiet", "task_status": "PENDING"}})
        return httpx.Response(
            200,
            json={"output": {"task_status": "FAILED", "code": NO_SPEECH_UPSTREAM, "message": NO_SPEECH_UPSTREAM}},
        )

    client = DashScopeAsrClient(
        settings(tmp_path),
        httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _seconds: None,
    )
    with pytest.raises(NoSpeech) as caught:
        client.transcribe_long(build_filetrans_request(file_url="https://example.test/long.m4a"))
    assert caught.value.code == "no_speech"
    assert caught.value.message == NO_SPEECH_MESSAGE


def test_filetrans_subtask_without_speech_is_not_an_asr_failure(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/transcription"):
            return httpx.Response(200, json={"output": {"task_id": "task-sub", "task_status": "PENDING"}})
        return httpx.Response(
            200,
            json={
                "output": {
                    "task_status": "SUCCEEDED",
                    "results": [
                        {
                            "subtask_status": "FAILED",
                            "code": NO_SPEECH_UPSTREAM,
                            "message": NO_SPEECH_UPSTREAM,
                        }
                    ],
                }
            },
        )

    client = DashScopeAsrClient(
        settings(tmp_path),
        httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _seconds: None,
    )
    with pytest.raises(NoSpeech):
        client.transcribe_long(build_filetrans_request(file_url="https://example.test/long.m4a"))


def test_filetrans_task_failure_with_another_code_stays_a_failure(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/transcription"):
            return httpx.Response(200, json={"output": {"task_id": "task-down", "task_status": "PENDING"}})
        return httpx.Response(
            200,
            json={"output": {"task_status": "FAILED", "code": "InternalError", "message": "服务暂时不可用"}},
        )

    client = DashScopeAsrClient(
        settings(tmp_path),
        httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _seconds: None,
    )
    with pytest.raises(AsrError) as caught:
        client.transcribe_long(build_filetrans_request(file_url="https://example.test/long.m4a"))
    assert not isinstance(caught.value, NoSpeech)
    assert caught.value.message == "服务暂时不可用"
    assert NO_SPEECH_UPSTREAM not in caught.value.message

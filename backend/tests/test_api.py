import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.asr import SHORT_MODEL
from app.errors import NO_SPEECH_MESSAGE, NO_SPEECH_UPSTREAM, AsrError, InvalidAudio, NoSpeech
from app.jobs import JobStore, process_job
from app.main import MAX_UPLOAD_BYTES, create_app
from app.schemas import Sentence, Transcript
from tests.support import settings


def _processor(job_id, source, _settings, store, hotwords=None):
    store.update(
        job_id,
        status="completed",
        asr_model=SHORT_MODEL,
        duration_seconds=1.2,
        diarization=True,
        summary="要点：完成。",
        transcript=Transcript(
            text="你好",
            sentences=[Sentence(index=1, speaker_id=0, begin_ms=0, end_ms=400, text="你好")],
        ),
    )
    source.unlink(missing_ok=True)


def _client(tmp_path, token="", processor=_processor):
    app = create_app(settings(tmp_path, app_shared_token=token), processor=processor)
    return TestClient(app)


def test_health_and_create_job(tmp_path):
    client = _client(tmp_path)
    assert client.get("/health").json()["status"] == "ok"
    response = client.post(
        "/v1/transcriptions",
        files={"file": ("录音.m4a", b"not-really-audio", "audio/mp4")},
    )
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert body["diarization"] is True
    finished = client.get(f"/v1/transcriptions/{body['id']}")
    assert finished.status_code == 200
    assert finished.json()["status"] == "completed"
    assert finished.json()["summary"] == "要点：完成。"
    assert finished.json()["transcript"]["sentences"][0]["speaker_id"] == 0
    assert finished.json()["asr_model"] == SHORT_MODEL


def test_shared_token_is_not_the_provider_key(tmp_path):
    client = _client(tmp_path, token="app-token")
    assert client.get("/health").status_code == 200
    assert client.get("/v1/ping").status_code == 401
    assert client.get("/v1/ping", headers={"Authorization": "Bearer app-token"}).status_code == 200
    denied = client.post("/v1/transcriptions", files={"file": ("a.m4a", b"abc", "audio/mp4")})
    assert denied.status_code == 401
    allowed = client.post(
        "/v1/transcriptions",
        headers={"Authorization": "Bearer app-token"},
        files={"file": ("a.m4a", b"abc", "audio/mp4")},
    )
    assert allowed.status_code == 202
    assert client.get("/health").status_code == 200


def test_rejects_empty_unknown_and_oversized_uploads(tmp_path, monkeypatch):
    client = _client(tmp_path)
    empty = client.post("/v1/transcriptions", files={"file": ("a.m4a", b"", "audio/mp4")})
    assert empty.status_code == 400
    assert empty.json()["code"] == "invalid_audio"
    wrong = client.post("/v1/transcriptions", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert wrong.status_code == 400
    monkeypatch.setattr("app.main.MAX_UPLOAD_BYTES", 4)
    assert MAX_UPLOAD_BYTES > 4
    oversized = client.post("/v1/transcriptions", files={"file": ("a.wav", b"12345", "audio/wav")})
    assert oversized.status_code == 400
    missing = client.get("/v1/transcriptions/missing")
    assert missing.status_code == 404


def test_process_job_surfaces_known_errors_and_hides_unexpected_ones(tmp_path, monkeypatch):
    store = JobStore()
    config = settings(tmp_path)
    source = tmp_path / "memo.m4a"
    source.write_bytes(b"audio")
    job = store.create("memo.m4a")

    def boom(*_args, **_kwargs):
        raise InvalidAudio("无法读取音频。")

    monkeypatch.setattr("app.jobs.transcribe", boom)
    process_job(job.id, source, config, store, http=httpx.Client())
    assert store.get(job.id).status == "failed"
    assert store.get(job.id).error == "无法读取音频。"
    assert store.get(job.id).error_code == "invalid_audio"
    assert not source.exists()

    source.write_bytes(b"audio")
    other = store.create("memo.m4a")

    def crash(*_args, **_kwargs):
        raise RuntimeError("socket down")

    monkeypatch.setattr("app.jobs.transcribe", crash)
    process_job(other.id, source, config, store, http=httpx.Client())
    assert store.get(other.id).error == "转写失败。请查看后端日志。"
    assert store.get(other.id).error_code is None
    assert "socket down" not in store.get(other.id).error


def test_no_speech_is_not_a_generic_failure(tmp_path, monkeypatch):
    store = JobStore()
    config = settings(tmp_path)

    def finish(name, error):
        source = tmp_path / name
        source.write_bytes(b"audio")
        job = store.create(name)

        def explode(*_args, **_kwargs):
            raise error

        monkeypatch.setattr("app.jobs.transcribe", explode)
        process_job(job.id, source, config, store, http=httpx.Client())
        return store.get(job.id)

    quiet = finish("quiet.m4a", NoSpeech(NO_SPEECH_UPSTREAM))
    assert quiet.status == "failed"
    assert quiet.error_code == "no_speech"
    assert quiet.error == NO_SPEECH_MESSAGE
    assert quiet.transcript is None

    raw = finish("raw.m4a", AsrError(NO_SPEECH_UPSTREAM))
    assert raw.error_code == "no_speech"
    assert raw.error == NO_SPEECH_MESSAGE

    down = finish("down.m4a", AsrError("上游请求失败（HTTP 502）。"))
    assert down.status == "failed"
    assert down.error_code == "asr"
    assert down.error == "上游请求失败（HTTP 502）。"


def test_job_json_exposes_no_speech_code(tmp_path, monkeypatch):
    def quiet(*_args, **_kwargs):
        raise NoSpeech(NO_SPEECH_UPSTREAM)

    monkeypatch.setattr("app.jobs.transcribe", quiet)
    client = _client(tmp_path, processor=process_job)
    created = client.post(
        "/v1/transcriptions",
        files={"file": ("录音.m4a", b"not-really-audio", "audio/mp4")},
    )
    assert created.status_code == 202
    body = client.get(f"/v1/transcriptions/{created.json()['id']}").json()
    assert body["status"] == "failed"
    assert body["error_code"] == "no_speech"
    assert body["error"] == NO_SPEECH_MESSAGE
    assert body["transcript"] is None

    def outage(*_args, **_kwargs):
        raise AsrError("上游请求失败（HTTP 503）。")

    monkeypatch.setattr("app.jobs.transcribe", outage)
    failed = client.post(
        "/v1/transcriptions",
        files={"file": ("录音.m4a", b"not-really-audio", "audio/mp4")},
    )
    failed_body = client.get(f"/v1/transcriptions/{failed.json()['id']}").json()
    assert failed_body["status"] == "failed"
    assert failed_body["error_code"] == "asr"
    assert failed_body["error"] == "上游请求失败（HTTP 503）。"


def test_hotwords_are_optional_and_forwarded_without_a_token(tmp_path):
    seen = []

    def processor(job_id, source, _settings, store, hotwords=None):
        seen.append(hotwords)
        _processor(job_id, source, _settings, store)

    client = _client(tmp_path, processor=processor)
    missing = client.post("/v1/transcriptions", files={"file": ("a.m4a", b"abc", "audio/mp4")})
    assert missing.status_code == 202
    assert seen[-1] == []

    blank = client.post(
        "/v1/transcriptions",
        data={"hotwords": "[]"},
        files={"file": ("a.m4a", b"abc", "audio/mp4")},
    )
    assert blank.status_code == 202
    assert seen[-1] == []

    payload = json.dumps([{"text": "祺元", "weight": 5}, "洛柯"], ensure_ascii=False)
    sent = client.post(
        "/v1/transcriptions",
        data={"hotwords": payload},
        files={"file": ("a.m4a", b"abc", "audio/mp4")},
    )
    assert sent.status_code == 202
    assert [(word.text, word.weight) for word in seen[-1]] == [("祺元", 5), ("洛柯", 4)]

    rejected = client.post(
        "/v1/transcriptions",
        data={"hotwords": json.dumps([{"text": "祺元", "weight": 9}])},
        files={"file": ("a.m4a", b"abc", "audio/mp4")},
    )
    assert rejected.status_code == 400
    assert rejected.json()["code"] == "invalid_hotwords"
    assert len(seen) == 3


def test_object_url_helpers(tmp_path):
    from app.storage import build_storage, object_http_url

    assert object_http_url(key="transcriptions/a.m4a", public_base="https://cdn.example.test/bucket/", presigned=None) == (
        "https://cdn.example.test/bucket/transcriptions/a.m4a"
    )
    configured = settings(
        tmp_path,
        object_storage_endpoint="https://oss-cn-beijing.aliyuncs.com",
        object_storage_bucket="voice-memos",
        object_storage_access_key_id="placeholder-id",
        object_storage_access_key_secret="placeholder-secret",
    )
    storage = build_storage(configured)
    assert storage is not None
    assert storage._client is None
    assert build_storage(settings(tmp_path)) is None

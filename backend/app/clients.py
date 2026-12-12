"""DashScope HTTP calls.

The API key is attached as a request header and is never written into the JSON
body. The filetrans result file is downloaded without that header so the key is
not sent to the result host.
"""

from __future__ import annotations

import time

import httpx

from app.asr import (
    authorized_headers,
    filetrans_submit_headers,
    flash_headers,
    parse_filetrans_document,
    parse_flash_response,
)
from app.config import Settings
from app.errors import NO_SPEECH_UPSTREAM, AppError, AsrError, NoSpeech, SummaryError, indicates_no_speech
from app.schemas import Transcript
from app.summary import assert_text_only_summary_request, extract_summary_text


class DashScopeAsrClient:
    def __init__(self, settings: Settings, http: httpx.Client, sleep=time.sleep):
        self._settings = settings
        self._http = http
        self._sleep = sleep

    def transcribe_short(self, body: dict) -> Transcript:
        key = self._settings.require_api_key()
        response = self._http.post(
            self._url("/services/aigc/multimodal-generation/generation"),
            headers=flash_headers(key),
            json=body,
            timeout=180,
        )
        _raise_for_asr(response)
        return parse_flash_response(response.json())

    def transcribe_long(self, body: dict) -> Transcript:
        key = self._settings.require_api_key()
        response = self._http.post(
            self._url("/services/audio/asr/transcription"),
            headers=filetrans_submit_headers(key),
            json=body,
            timeout=60,
        )
        _raise_for_asr(response)
        payload = response.json()
        task_id = str((payload.get("output") or {}).get("task_id") or "")
        if not task_id:
            raise AsrError("长音频任务没有返回 task_id。")
        document_url = self._poll_transcription_url(task_id, key)
        downloaded = self._http.get(document_url, timeout=60)
        _raise_for_asr(downloaded)
        return parse_filetrans_document(downloaded.json())

    def _poll_transcription_url(self, task_id: str, api_key: str) -> str:
        deadline = time.monotonic() + self._settings.filetrans_poll_timeout_seconds
        url = self._url(f"/tasks/{task_id}")
        headers = authorized_headers(api_key)
        while True:
            response = self._http.get(url, headers=headers, timeout=60)
            _raise_for_asr(response)
            output = (response.json() or {}).get("output") or {}
            status = output.get("task_status")
            if status == "SUCCEEDED":
                return _transcription_url(output)
            if status in {"FAILED", "CANCELED", "UNKNOWN"}:
                _raise_asr_outcome(output.get("code"), output.get("message"), str(status))
            if time.monotonic() >= deadline:
                raise AsrError("长音频转写超时。")
            self._sleep(self._settings.filetrans_poll_interval_seconds)

    def _url(self, path: str) -> str:
        return self._settings.dashscope_api_base.rstrip("/") + path


class DashScopeSummarizer:
    def __init__(self, settings: Settings, http: httpx.Client):
        self._settings = settings
        self._http = http

    def summarize(self, body: dict) -> str:
        assert_text_only_summary_request(body)
        key = self._settings.require_api_key()
        response = self._http.post(
            self._settings.dashscope_api_base.rstrip("/")
            + "/services/aigc/text-generation/generation",
            headers=authorized_headers(key),
            json=body,
            timeout=120,
        )
        _raise_for_status(response, SummaryError)
        return extract_summary_text(response.json())


def _transcription_url(output: dict) -> str:
    results = output.get("results") or []
    for item in results:
        if item.get("subtask_status") == "SUCCEEDED" and item.get("transcription_url"):
            return str(item["transcription_url"])
    failed = next((item for item in results if item.get("subtask_status") == "FAILED"), None)
    if failed:
        _raise_asr_outcome(failed.get("code"), failed.get("message"), "长音频子任务失败")
    raise AsrError("长音频任务没有 transcription_url。")


def _raise_asr_outcome(code: object, message: object, fallback: str) -> None:
    if indicates_no_speech(code, message):
        raise NoSpeech(str(message or code or NO_SPEECH_UPSTREAM))
    raise AsrError(str(message or code or fallback))


def _json_dict(response: httpx.Response) -> dict:
    try:
        payload = response.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _raise_for_asr(response: httpx.Response) -> None:
    if response.status_code < 400:
        return
    payload = _json_dict(response)
    output = payload.get("output") if isinstance(payload.get("output"), dict) else {}
    if indicates_no_speech(payload.get("code"), payload.get("message"), output.get("code"), output.get("message")):
        upstream = payload.get("message") or output.get("message") or payload.get("code") or NO_SPEECH_UPSTREAM
        raise NoSpeech(str(upstream))
    raise AsrError(_response_message(response))


def _raise_for_status(response: httpx.Response, error_type: type[AppError]) -> None:
    if response.status_code < 400:
        return
    message = _response_message(response)
    raise error_type(message)


def _response_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except Exception:
        payload = None
    if isinstance(payload, dict):
        message = payload.get("message") or (payload.get("output") or {}).get("message")
        if message:
            return str(message)[:500]
    text = (response.text or "").strip()
    if text:
        return text[:500]
    return f"上游请求失败（HTTP {response.status_code}）。"

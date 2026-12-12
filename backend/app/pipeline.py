"""Transcribe once, then summarize the transcript text."""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from uuid import uuid4

from app.asr import (
    MONO_FORMAT,
    MONO_MIME,
    MONO_SAMPLE_RATE_HZ,
    AsrRoute,
    build_filetrans_request,
    build_flash_request,
    diarization_warning_for,
    select_route,
)
from app.audio import downmix_to_mono, probe_audio
from app.config import Settings
from app.errors import StorageNotConfigured
from app.schemas import PreprocessInfo, TranscriptionPayload, Transcript
from app.storage import ObjectStorage
from app.summary import build_summary_request, render_transcript_for_summary

logger = logging.getLogger(__name__)


class AsrGateway:
    def transcribe_short(self, body: dict) -> Transcript:
        raise NotImplementedError

    def transcribe_long(self, body: dict) -> Transcript:
        raise NotImplementedError


class SummaryGateway:
    def summarize(self, body: dict) -> str:
        raise NotImplementedError


def audio_data_uri(path: Path, mime: str = MONO_MIME) -> str:
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def transcribe(
    source: Path,
    settings: Settings,
    *,
    asr: AsrGateway,
    summarizer: SummaryGateway,
    storage: ObjectStorage | None,
    probe=probe_audio,
    downmix=downmix_to_mono,
    hotwords: list | None = None,
) -> TranscriptionPayload:
    settings.require_api_key()
    settings.require_asr_models()
    summary_model = settings.require_summary_model()

    info = probe(source)
    route = select_route(info.duration_seconds)
    warning = diarization_warning_for(info.duration_seconds, route)
    mono_path = source.with_name(f"{source.stem}-mono.{MONO_FORMAT}")
    object_key: str | None = None
    try:
        downmix(source, mono_path)
        preprocess = PreprocessInfo(
            downmixed_to_mono=True,
            channels_in=info.channels,
            channels_out=1,
            sample_rate_hz=MONO_SAMPLE_RATE_HZ,
            format=MONO_FORMAT,
        )
        if route is AsrRoute.FLASH:
            body = build_flash_request(data=audio_data_uri(mono_path), hotwords=hotwords)
            logger.info(
                "asr route=flash duration=%.2fs channels_in=%s hotwords=%d",
                info.duration_seconds,
                info.channels,
                len(hotwords or []),
            )
            transcript = asr.transcribe_short(body)
            model = body["model"]
        else:
            if storage is None:
                raise StorageNotConfigured(
                    "长音频需要对象存储才能生成公网 URL。请在后端配置 OBJECT_STORAGE_*"
                    "（阿里云 OSS 的 S3 兼容接口，或其他 S3 兼容存储）。"
                )
            key = f"transcriptions/{uuid4().hex}.{MONO_FORMAT}"
            file_url = storage.upload_and_get_url(mono_path, key, MONO_MIME)
            object_key = key
            body = build_filetrans_request(file_url=file_url, hotwords=hotwords)
            logger.info(
                "asr route=filetrans duration=%.2fs object_key=%s hotwords=%d",
                info.duration_seconds,
                object_key,
                len(hotwords or []),
            )
            transcript = asr.transcribe_long(body)
            model = body["model"]

        rendered = render_transcript_for_summary(transcript)
        if rendered:
            summary_body = build_summary_request(transcript_text=rendered, model=summary_model)
            summary = summarizer.summarize(summary_body)
        else:
            summary = ""
        return TranscriptionPayload(
            duration_seconds=info.duration_seconds,
            asr_model=model,
            preprocess=preprocess,
            diarization_warning=warning,
            transcript=transcript,
            summary=summary,
        )
    finally:
        mono_path.unlink(missing_ok=True)
        if object_key and storage is not None:
            try:
                storage.delete(object_key)
            except Exception:
                logger.warning("failed to delete temporary object %s", object_key)

from __future__ import annotations

import logging
from pathlib import Path
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, File, Form, Header, Request, UploadFile
from fastapi.responses import JSONResponse

from app import __version__
from app.asr import parse_hotwords_field
from app.audio import assert_supported_filename
from app.config import Settings
from app.errors import AppError, InvalidAudio, NotFound, Unauthorized
from app.jobs import JobStore, process_job
from app.schemas import JobOut

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024


def create_app(settings: Settings | None = None, processor=process_job) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(
        title="语音转写 API",
        version=__version__,
        description=(
            "导入语音备忘录录音，转写成带说话人的文本，再生成摘要。"
            "百炼 API Key 只存在于后端环境变量。"
        ),
    )
    app.state.settings = settings
    app.state.jobs = JobStore()
    app.state.processor = processor

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message})

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/ping")
    def ping(
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict[str, str]:
        _check_token(request.app.state.settings, authorization)
        return {"status": "ok"}

    @app.get("/")
    def root() -> dict[str, str]:
        return {"service": "voice-memo-transcript", "version": __version__, "docs": "/docs"}

    @app.post("/v1/transcriptions", response_model=JobOut, status_code=202)
    async def create_transcription(
        request: Request,
        background: BackgroundTasks,
        file: UploadFile = File(...),
        hotwords: str | None = Form(default=None),
        authorization: str | None = Header(default=None),
    ) -> JobOut:
        current: Settings = request.app.state.settings
        _check_token(current, authorization)
        parsed_hotwords = parse_hotwords_field(hotwords)
        filename = _safe_filename(file.filename)
        assert_supported_filename(filename)
        incoming = _incoming_path(current, filename)
        try:
            written = await _write_upload(file, incoming)
        except AppError:
            incoming.unlink(missing_ok=True)
            raise
        except Exception:
            incoming.unlink(missing_ok=True)
            raise InvalidAudio("保存上传文件失败。") from None
        if written <= 0:
            incoming.unlink(missing_ok=True)
            raise InvalidAudio("文件是空的。")
        store: JobStore = request.app.state.jobs
        job = store.create(filename)
        destination = _upload_path(current, job.id, filename)
        incoming.rename(destination)
        background.add_task(
            request.app.state.processor,
            job.id,
            destination,
            current,
            store,
            hotwords=parsed_hotwords,
        )
        return job

    @app.get("/v1/transcriptions/{job_id}", response_model=JobOut)
    def get_transcription(
        job_id: str,
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> JobOut:
        _check_token(request.app.state.settings, authorization)
        job = request.app.state.jobs.get(job_id)
        if job is None:
            raise NotFound("找不到这个转写任务。")
        return job

    return app


def _check_token(settings: Settings, authorization: str | None) -> None:
    expected = settings.app_shared_token.strip()
    if not expected:
        return
    if authorization != f"Bearer {expected}":
        raise Unauthorized("App 口令不正确。这不是百炼 API Key。")


def _safe_filename(filename: str | None) -> str:
    name = Path(filename or "recording.m4a").name
    if name in {"", ".", ".."}:
        return "recording.m4a"
    return name[:200]


def _suffix(filename: str) -> str:
    return Path(filename).suffix.lower()


def _upload_dir(settings: Settings) -> Path:
    directory = settings.data_dir / "uploads"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _incoming_path(settings: Settings, filename: str) -> Path:
    return _upload_dir(settings) / f"incoming-{uuid4().hex}{_suffix(filename)}"


def _upload_path(settings: Settings, job_id: str, filename: str) -> Path:
    return _upload_dir(settings) / f"{job_id}{_suffix(filename)}"


async def _write_upload(upload: UploadFile, destination: Path) -> int:
    size = 0
    try:
        with destination.open("wb") as handle:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise InvalidAudio("文件超过 2 GB。")
                handle.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return size


app = create_app()

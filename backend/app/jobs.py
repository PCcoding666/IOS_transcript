from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from uuid import uuid4

import httpx

from app.clients import DashScopeAsrClient, DashScopeSummarizer
from app.config import Settings
from app.errors import AppError
from app.pipeline import transcribe
from app.schemas import JobOut
from app.storage import build_storage

logger = logging.getLogger(__name__)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, JobOut] = {}
        self._lock = threading.Lock()

    def create(self, filename: str) -> JobOut:
        job = JobOut(id=str(uuid4()), status="queued", filename=filename, created_at=utc_now())
        with self._lock:
            self._jobs[job.id] = job
        return job

    def get(self, job_id: str) -> JobOut | None:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **changes) -> JobOut:
        with self._lock:
            updated = self._jobs[job_id].model_copy(update=changes)
            self._jobs[job_id] = updated
            return updated


def process_job(
    job_id: str,
    source,
    settings: Settings,
    store: JobStore,
    http: httpx.Client | None = None,
    hotwords: list | None = None,
) -> None:
    store.update(job_id, status="processing")
    owns_client = http is None
    client = http or httpx.Client()
    try:
        payload = transcribe(
            source,
            settings,
            asr=DashScopeAsrClient(settings, client),
            summarizer=DashScopeSummarizer(settings, client),
            storage=build_storage(settings),
            hotwords=hotwords,
        )
        store.update(
            job_id,
            status="completed",
            error=None,
            duration_seconds=payload.duration_seconds,
            asr_model=payload.asr_model,
            preprocess=payload.preprocess,
            diarization_warning=payload.diarization_warning,
            transcript=payload.transcript,
            summary=payload.summary,
        )
        logger.info("job %s completed model=%s duration=%.2fs", job_id, payload.asr_model, payload.duration_seconds)
    except AppError as exc:
        logger.warning("job %s failed: %s", job_id, exc.message)
        store.update(job_id, status="failed", error=exc.message)
    except Exception:
        logger.exception("job %s failed", job_id)
        store.update(job_id, status="failed", error="转写失败。请查看后端日志。")
    finally:
        try:
            source.unlink(missing_ok=True)
        except TypeError:
            if source.exists():
                source.unlink()
        if owns_client:
            client.close()

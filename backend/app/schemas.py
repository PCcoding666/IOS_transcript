from typing import Literal

from pydantic import BaseModel, Field


class Sentence(BaseModel):
    index: int
    speaker_id: int | None = None
    begin_ms: int
    end_ms: int
    text: str


class Transcript(BaseModel):
    text: str
    sentences: list[Sentence] = Field(default_factory=list)


class PreprocessInfo(BaseModel):
    downmixed_to_mono: bool
    channels_in: int | None = None
    channels_out: int
    sample_rate_hz: int
    format: str


class TranscriptionPayload(BaseModel):
    duration_seconds: float
    asr_model: str
    preprocess: PreprocessInfo
    diarization_warning: str | None = None
    transcript: Transcript
    summary: str


class JobOut(BaseModel):
    id: str
    status: Literal["queued", "processing", "completed", "failed"]
    filename: str
    created_at: str
    duration_seconds: float | None = None
    asr_model: str | None = None
    diarization: bool = True
    preprocess: PreprocessInfo | None = None
    diarization_warning: str | None = None
    transcript: Transcript | None = None
    summary: str | None = None
    error: str | None = None
    # Kept on `failed` so clients that only stop polling for completed/failed
    # do not wait until timeout. `no_speech` is an empty result, not an outage.
    error_code: str | None = None

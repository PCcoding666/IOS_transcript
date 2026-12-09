import base64
import json
from pathlib import Path

import pytest

from app.asr import LONG_MODEL, SHORT_MODEL
from app.audio import probe_audio
from app.errors import StorageNotConfigured
from app.pipeline import transcribe
from app.summary import assert_text_only_summary_request, render_transcript_for_summary
from tests.support import sample_transcript, settings, write_stereo_tone


class RecordingAsr:
    def __init__(self, transcript):
        self.transcript = transcript
        self.short_bodies = []
        self.long_bodies = []

    def transcribe_short(self, body):
        self.short_bodies.append(body)
        return self.transcript

    def transcribe_long(self, body):
        self.long_bodies.append(body)
        return self.transcript


class RecordingSummary:
    def __init__(self):
        self.bodies = []

    def summarize(self, body):
        assert_text_only_summary_request(body)
        self.bodies.append(body)
        return "要点：周五发布。\n结论：双方同意。"


class RecordingStorage:
    def __init__(self):
        self.uploads = []
        self.deleted = []

    def upload_and_get_url(self, path, key, content_type):
        self.uploads.append(
            {"bytes": Path(path).read_bytes(), "key": key, "content_type": content_type}
        )
        return f"https://example.test/{key}"

    def delete(self, key):
        self.deleted.append(key)


class ExplodingStorage:
    def upload_and_get_url(self, path, key, content_type):
        raise AssertionError("short audio must not be uploaded")

    def delete(self, key):
        raise AssertionError("short audio must not delete an object")


def _run(tmp_path, duration, storage, hotwords=None):
    source = tmp_path / "memo.wav"
    write_stereo_tone(source, seconds=0.3)
    transcript = sample_transcript()
    asr = RecordingAsr(transcript)
    summarizer = RecordingSummary()

    def probe(path):
        info = probe_audio(path)
        return type(info)(duration_seconds=duration, channels=info.channels, sample_rate=info.sample_rate)

    result = transcribe(
        source,
        settings(tmp_path),
        asr=asr,
        summarizer=summarizer,
        storage=storage,
        probe=probe,
        hotwords=hotwords,
    )
    return result, asr, summarizer, storage


def test_short_audio_uses_flash_base64_and_summarizes_text(tmp_path):
    result, asr, summarizer, _storage = _run(tmp_path, duration=300, storage=ExplodingStorage())

    assert result.asr_model == SHORT_MODEL
    assert result.preprocess.channels_out == 1
    assert result.preprocess.downmixed_to_mono is True
    assert result.diarization_warning is None
    body = asr.short_bodies[0]
    assert asr.long_bodies == []
    assert body["model"] == SHORT_MODEL
    assert body["parameters"]["speaker_diarization_enabled"] is True
    data = body["input"]["messages"][0]["content"][0]["input_audio"]["data"]
    encoded = data.split(",", 1)[1]
    mono = tmp_path / "decoded.m4a"
    mono.write_bytes(base64.b64decode(encoded))
    assert probe_audio(mono).channels == 1

    summary_body = summarizer.bodies[0]
    rendered = render_transcript_for_summary(sample_transcript())
    assert summary_body["input"]["messages"][1]["content"] == rendered
    assert "https://" not in summary_body["input"]["messages"][1]["content"]
    assert "input_audio" not in json.dumps(summary_body)
    assert result.summary.startswith("要点")


def test_long_audio_uses_filetrans_url_and_not_audio_in_summary(tmp_path):
    storage = RecordingStorage()
    result, asr, summarizer, storage = _run(tmp_path, duration=300.01, storage=storage)

    assert result.asr_model == LONG_MODEL
    assert asr.short_bodies == []
    body = asr.long_bodies[0]
    assert body["model"] == LONG_MODEL
    assert body["parameters"]["diarization_enabled"] is True
    assert body["input"]["file_urls"] == [f"https://example.test/{storage.uploads[0]['key']}"]
    uploaded = tmp_path / "uploaded.m4a"
    uploaded.write_bytes(storage.uploads[0]["bytes"])
    assert probe_audio(uploaded).channels == 1
    assert storage.uploads[0]["content_type"] == "audio/mp4"
    assert storage.deleted == [storage.uploads[0]["key"]]

    user_text = summarizer.bodies[0]["input"]["messages"][1]["content"]
    assert user_text == render_transcript_for_summary(sample_transcript())
    assert "example.test" not in user_text
    assert "file_urls" not in json.dumps(summarizer.bodies[0])


def test_pipeline_sends_vocabulary_only_when_hotwords_exist(tmp_path):
    words = [{"text": "祺元", "weight": 4}, {"text": "洛柯", "weight": 5}]

    _, short, _, _ = _run(tmp_path, duration=10, storage=ExplodingStorage(), hotwords=words)
    assert short.short_bodies[0]["parameters"]["vocabulary"] == {"祺元": 4, "洛柯": 5}
    assert short.short_bodies[0]["parameters"]["speaker_diarization_enabled"] is True
    assert "vocabulary_id" not in short.short_bodies[0]["parameters"]

    _, long, _, _ = _run(tmp_path, duration=600, storage=RecordingStorage(), hotwords=words)
    assert long.long_bodies[0]["parameters"]["vocabulary"] == {"祺元": 4, "洛柯": 5}
    assert long.long_bodies[0]["parameters"]["diarization_enabled"] is True
    assert "vocabulary_id" not in long.long_bodies[0]["parameters"]

    _, empty_short, _, _ = _run(tmp_path, duration=10, storage=ExplodingStorage(), hotwords=[])
    assert "vocabulary" not in empty_short.short_bodies[0]["parameters"]
    _, empty_long, _, _ = _run(tmp_path, duration=600, storage=RecordingStorage(), hotwords=[])
    assert "vocabulary" not in empty_long.long_bodies[0]["parameters"]


def test_long_audio_without_storage_fails_before_asr(tmp_path):
    source = tmp_path / "memo.wav"
    write_stereo_tone(source, seconds=0.2)
    asr = RecordingAsr(sample_transcript())

    def probe(path):
        info = probe_audio(path)
        return type(info)(duration_seconds=600, channels=info.channels, sample_rate=info.sample_rate)

    with pytest.raises(StorageNotConfigured):
        transcribe(
            source,
            settings(tmp_path),
            asr=asr,
            summarizer=RecordingSummary(),
            storage=None,
            probe=probe,
        )
    assert asr.short_bodies == []
    assert asr.long_bodies == []


def test_over_two_hours_warns_but_still_uses_filetrans(tmp_path):
    result, asr, _summarizer, _storage = _run(
        tmp_path, duration=(2 * 60 * 60) + 5, storage=RecordingStorage()
    )
    assert result.asr_model == LONG_MODEL
    assert result.diarization_warning
    assert asr.long_bodies[0]["parameters"]["diarization_enabled"] is True


def test_empty_transcript_does_not_call_the_summary_model(tmp_path):
    source = tmp_path / "memo.wav"
    write_stereo_tone(source, seconds=0.2)
    asr = RecordingAsr(sample_transcript().model_copy(update={"text": "  ", "sentences": []}))
    summarizer = RecordingSummary()

    def probe(path):
        info = probe_audio(path)
        return type(info)(duration_seconds=4, channels=info.channels, sample_rate=info.sample_rate)

    result = transcribe(
        source,
        settings(tmp_path),
        asr=asr,
        summarizer=summarizer,
        storage=ExplodingStorage(),
        probe=probe,
    )
    assert summarizer.bodies == []
    assert result.summary == ""

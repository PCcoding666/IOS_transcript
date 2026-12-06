from pathlib import Path

import pytest

from app.audio import downmix_to_mono, ffmpeg_mono_command, probe_audio
from tests.support import write_stereo_tone


def test_downmix_command_forces_mono_m4a():
    command = ffmpeg_mono_command("ffmpeg", Path("in.wav"), Path("out.m4a"))

    assert command[0] == "ffmpeg"
    assert "-ac" in command
    assert command[command.index("-ac") + 1] == "1"
    assert "-ar" in command
    assert command[command.index("-ar") + 1] == "16000"
    assert "-vn" in command
    assert command[-1].endswith(".m4a")
    joined = " ".join(command)
    assert "shell" not in joined


def test_ffmpeg_downmix_produces_one_channel(tmp_path):
    source = tmp_path / "stereo.wav"
    destination = tmp_path / "mono.m4a"
    write_stereo_tone(source, seconds=0.4)

    original = probe_audio(source)
    assert original.channels == 2
    downmix_to_mono(source, destination)
    mono = probe_audio(destination)

    assert mono.channels == 1
    assert mono.sample_rate == 16000
    assert destination.suffix == ".m4a"
    assert mono.duration_seconds == pytest.approx(original.duration_seconds, abs=0.3)

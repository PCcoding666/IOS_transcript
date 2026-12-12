"""The phone retry policy is exercised by ios/tests/UploadRetryTests.swift on macOS CI.

These checks run on the backend runner too, so a foreground upload or an
unbounded retry cannot land without a failing test.
"""

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
IOS = ROOT / "ios"


def _text(path: str) -> str:
    return (IOS / path).read_text(encoding="utf-8")


def test_upload_uses_a_background_session_and_bounded_retries():
    retry = _text("VoiceMemoTranscript/UploadRetry.swift")
    center = _text("VoiceMemoTranscript/BackgroundUploadCenter.swift")
    store = _text("VoiceMemoTranscript/MemoStore.swift")
    client = _text("VoiceMemoTranscript/TranscriptionClient.swift")
    app = _text("VoiceMemoTranscript/VoiceMemoTranscriptApp.swift")
    detail = _text("VoiceMemoTranscript/MemoDetailView.swift")
    project = (IOS / "gen_xcodeproj.py").read_text(encoding="utf-8")
    pbx = (IOS / "VoiceMemoTranscript.xcodeproj/project.pbxproj").read_text(encoding="utf-8")

    assert "static let maxAttempts = 5" in retry
    assert "URLError.networkConnectionLost.rawValue" in retry
    assert "hasAPIMessage" in retry
    assert "重新转写" in retry

    assert "URLSessionConfiguration.background(withIdentifier:" in center
    assert "isDiscretionary = false" in center
    assert "sessionSendsLaunchEvents = true" in center
    assert center.count("URLSessionConfiguration.background(withIdentifier:") == 1

    assert "上传未完成，请重试。" not in store
    assert "BackgroundUploadCenter" in store
    assert "resetAttempts: true" in store
    assert ".upload(for:" not in client
    assert "func prepareUpload(" in client
    assert "session.upload" not in client

    assert "handleEventsForBackgroundURLSession" in app
    assert "重新转写" in detail
    assert "activityLine" in detail

    for name in ("UploadRetry.swift", "BackgroundUploadCenter.swift"):
        assert name in project
        assert name in pbx

    assert "UIBackgroundModes" not in (IOS / "VoiceMemoTranscript/Info.plist").read_text(encoding="utf-8")
    workflow = (ROOT / ".github/workflows/ios.yml").read_text(encoding="utf-8")
    assert "VoiceMemoTranscript/Models.swift" in workflow


def test_upload_retry_swift_tests_when_swiftc_is_available():
    # Ubuntu CI has a Linux swiftc with no Combine or background URLSession.
    # The macOS iOS workflow is what compiles and runs these tests.
    if platform.system() != "Darwin":
        pytest.skip("Apple swiftc is required; the iOS workflow compiles these tests")
    swiftc = shutil.which("swiftc")
    if swiftc is None:
        pytest.skip("swiftc is not installed; the iOS workflow compiles these tests")
    binary = Path("/tmp/upload-retry-tests")
    sources = [
        "VoiceMemoTranscript/AppSettings.swift",
        "VoiceMemoTranscript/Models.swift",
        "VoiceMemoTranscript/TranscriptionClient.swift",
        "VoiceMemoTranscript/UploadRetry.swift",
        "VoiceMemoTranscript/BackgroundUploadCenter.swift",
        "tests/UploadRetryTests.swift",
    ]
    compiled = subprocess.run(
        [swiftc, "-swift-version", "5", "-parse-as-library", "-o", str(binary), "-framework", "Combine", *sources],
        cwd=IOS,
        check=False,
        capture_output=True,
        text=True,
    )
    assert compiled.returncode == 0, compiled.stderr
    ran = subprocess.run([str(binary)], check=False, capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr
    assert "ok" in ran.stdout

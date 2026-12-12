# Bailian / DashScope uses this when recognition finished and the audio had no words.
# It is an empty result, not a transport or request failure.
NO_SPEECH_UPSTREAM = "ASR_RESPONSE_HAVE_NO_WORDS"
NO_SPEECH_MESSAGE = "没有检测到人声"


class AppError(Exception):
    status = 400
    code = "error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def indicates_no_speech(*values: object) -> bool:
    for value in values:
        if value is None:
            continue
        if NO_SPEECH_UPSTREAM in str(value):
            return True
    return False


class InvalidAudio(AppError):
    code = "invalid_audio"


class InvalidHotwords(AppError):
    code = "invalid_hotwords"


class AudioTooLong(AppError):
    status = 413
    code = "audio_too_long"


class UnsupportedMedia(AppError):
    code = "unsupported_media"


class StorageNotConfigured(AppError):
    status = 503
    code = "storage_not_configured"


class ConfigError(AppError):
    status = 500
    code = "config"


class Unauthorized(AppError):
    status = 401
    code = "unauthorized"


class NotFound(AppError):
    status = 404
    code = "not_found"


class AsrError(AppError):
    status = 502
    code = "asr"


class NoSpeech(AppError):
    """ASR accepted the audio and found no recognizable speech."""

    code = "no_speech"

    def __init__(self, upstream: str = NO_SPEECH_UPSTREAM):
        super().__init__(NO_SPEECH_MESSAGE)
        self.upstream = upstream


class SummaryError(AppError):
    status = 502
    code = "summary"


class AudioPreprocessError(AppError):
    code = "preprocess"

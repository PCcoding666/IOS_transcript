class AppError(Exception):
    status = 400
    code = "error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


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


class SummaryError(AppError):
    status = 502
    code = "summary"


class AudioPreprocessError(AppError):
    code = "preprocess"

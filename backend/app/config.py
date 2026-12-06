from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.asr import LONG_MODEL, SHORT_MODEL
from app.errors import ConfigError

DEFAULT_API_BASE = "https://YOUR_WORKSPACE_ID.cn-beijing.maas.aliyuncs.com/api/v1"
DEFAULT_SUMMARY_MODEL = "qwen-plus"


class Settings(BaseSettings):
    """Runtime configuration. Secrets come from the environment, never from the app."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    dashscope_api_key: str = ""
    dashscope_api_base: str = DEFAULT_API_BASE

    asr_short_model: str = SHORT_MODEL
    asr_long_model: str = LONG_MODEL
    short_audio_max_seconds: float = 300

    summary_model: str = DEFAULT_SUMMARY_MODEL

    app_shared_token: str = ""
    data_dir: Path = Path("./data")

    object_storage_endpoint: str = ""
    object_storage_region: str = "cn-beijing"
    object_storage_bucket: str = ""
    object_storage_access_key_id: str = ""
    object_storage_access_key_secret: str = ""
    object_storage_url_ttl_seconds: int = 7200
    object_storage_public_base_url: str = ""
    object_storage_addressing_style: str = "virtual"

    filetrans_poll_interval_seconds: float = 3
    filetrans_poll_timeout_seconds: float = 1800

    def require_api_key(self) -> str:
        key = self.dashscope_api_key.strip()
        if not key:
            raise ConfigError(
                "后端未配置 DASHSCOPE_API_KEY。请在服务器环境变量中设置，不要写入 App。"
            )
        return key

    def require_asr_models(self) -> tuple[str, str]:
        if self.asr_short_model != SHORT_MODEL or self.asr_long_model != LONG_MODEL:
            raise ConfigError(
                "v1 只使用 qwen-audio-3.1-asr-flash（不超过 5 分钟）和 "
                "qwen-audio-3.1-asr-flash-filetrans（更长的录音）。"
                "不要使用 qwen-audio-3.1-asr-flash-message。"
            )
        if self.short_audio_max_seconds != 300:
            raise ConfigError("v1 的短音频上限固定为 300 秒（5 分钟）。")
        return SHORT_MODEL, LONG_MODEL

    def require_summary_model(self) -> str:
        name = self.summary_model.strip()
        if not name:
            raise ConfigError("未配置摘要文本模型 SUMMARY_MODEL。")
        lowered = name.lower()
        if "asr" in lowered or "audio" in lowered:
            raise ConfigError("摘要必须使用文本模型，不能把音频模型用于总结。")
        return name

    def storage_configured(self) -> bool:
        return bool(
            self.object_storage_endpoint.strip()
            and self.object_storage_bucket.strip()
            and self.object_storage_access_key_id.strip()
            and self.object_storage_access_key_secret.strip()
        )

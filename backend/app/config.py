from functools import lru_cache
from typing import Literal
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = ""
    mysql_database: str = "ruanal"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    demo_mode: bool = Field(False, validation_alias="RUANAL_DEMO_MODE")
    workflow_database_url: str = Field("sqlite:///./data/workflow.sqlite3", validation_alias="RUANAL_WORKFLOW_DATABASE_URL")
    auth_database_path: str = Field("./data/sessions.sqlite3", validation_alias="RUANAL_AUTH_DATABASE_PATH")
    editor_password: str = Field("", validation_alias="RUANAL_EDITOR_PASSWORD")
    journalist_password: str = Field("", validation_alias="RUANAL_JOURNALIST_PASSWORD")
    cookie_secure: bool | None = Field(None, validation_alias="RUANAL_COOKIE_SECURE")
    session_seconds: int = Field(28800, ge=60, le=86400, validation_alias="RUANAL_SESSION_SECONDS")
    lease_seconds: int = Field(60, ge=10, le=120, validation_alias="RUANAL_LEASE_SECONDS")
    renew_seconds: int = Field(20, ge=1, le=60, validation_alias="RUANAL_RENEW_SECONDS")
    check_timeout_seconds: int = Field(5, ge=1, le=15, validation_alias="RUANAL_CHECK_TIMEOUT_SECONDS")
    media_ru_dir: str | None = Field(None, validation_alias="RUANAL_MEDIA_RU_DIR")
    media_ua_dir: str | None = Field(None, validation_alias="RUANAL_MEDIA_UA_DIR")
    ai_mode: Literal["disabled", "demo", "openai_compatible"] = Field("disabled", validation_alias="RUANAL_AI_MODE")
    ai_base_url: str = Field("https://api.openai.com/v1", validation_alias="RUANAL_AI_BASE_URL")
    ai_api_key: SecretStr = Field(default=SecretStr(""), validation_alias="RUANAL_AI_API_KEY", repr=False)
    ai_model: str = Field("", max_length=200, validation_alias="RUANAL_AI_MODEL")
    ai_embedding_model: str = Field("", max_length=200, validation_alias="RUANAL_AI_EMBEDDING_MODEL")
    ai_allow_source_processing: bool = Field(False, validation_alias="RUANAL_AI_ALLOW_SOURCE_PROCESSING")
    ai_timeout_seconds: int = Field(60, ge=2, le=180, validation_alias="RUANAL_AI_TIMEOUT_SECONDS")
    ai_max_messages: int = Field(200, ge=2, le=500, validation_alias="RUANAL_AI_MAX_MESSAGES")
    ai_top_k: int = Field(12, ge=2, le=24, validation_alias="RUANAL_AI_TOP_K")
    ai_max_text_chars: int = Field(6000, ge=200, le=12000, validation_alias="RUANAL_AI_MAX_TEXT_CHARS")
    ai_max_output_tokens: int = Field(7000, ge=1000, le=16000, validation_alias="RUANAL_AI_MAX_OUTPUT_TOKENS")
    ai_response_format: Literal["json_schema", "json_object"] = Field("json_schema", validation_alias="RUANAL_AI_RESPONSE_FORMAT")
    ai_token_limit_field: Literal["max_completion_tokens", "max_tokens"] = Field("max_completion_tokens", validation_alias="RUANAL_AI_TOKEN_LIMIT_FIELD")
    collector_enabled: bool = Field(False, validation_alias="RUANAL_COLLECTOR_ENABLED")
    collector_source_timezone: str = Field("", max_length=100, validation_alias="RUANAL_COLLECTOR_SOURCE_TIMEZONE")
    collector_lookback_days: int = Field(7, ge=1, le=30, validation_alias="RUANAL_COLLECTOR_LOOKBACK_DAYS")
    collector_limit_per_stream: int = Field(100, ge=1, le=500, validation_alias="RUANAL_COLLECTOR_LIMIT_PER_STREAM")

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", populate_by_name=True, extra="ignore")

    @model_validator(mode="after")
    def validate_view_lease(self):
        if self.renew_seconds + self.check_timeout_seconds >= self.lease_seconds:
            raise ValueError("Інтервал оновлення разом із часом очікування має бути коротшим за строк дозволеного перегляду")
        return self

    @property
    def database_url(self) -> str:
        return URL.create("mysql+pymysql", username=self.mysql_user, password=self.mysql_password,
                          host=self.mysql_host, port=self.mysql_port, database=self.mysql_database,
                          query={"charset": "utf8mb4"}).render_as_string(hide_password=False)

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def secure_cookie(self) -> bool:
        return self.cookie_secure if self.cookie_secure is not None else not self.demo_mode


@lru_cache
def get_settings() -> Settings:
    return Settings()

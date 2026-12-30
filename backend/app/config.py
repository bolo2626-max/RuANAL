from functools import lru_cache
from pydantic import Field, model_validator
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

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", populate_by_name=True, extra="ignore")

    @model_validator(mode="after")
    def validate_view_lease(self):
        if self.renew_seconds + self.check_timeout_seconds >= self.lease_seconds:
            raise ValueError("Renewal interval plus timeout must be shorter than the viewing lease")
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

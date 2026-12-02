import json
import os
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

DATABASE_URL_DRIVER_ERROR = "database_url must use postgresql+psycopg"
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


def _parse_cors_origins(value: object) -> list[str]:
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return []
        if stripped.startswith("["):
            parsed: object = json.loads(stripped)
            if not isinstance(parsed, list):
                raise ValueError("cors_origins must be a list of origins")
            raw_items = parsed
        else:
            raw_items = stripped.split(",")
    elif isinstance(value, (list, tuple)):
        raw_items = list(value)
    else:
        raise ValueError("cors_origins must be a list of origins or comma-separated string")

    origins: list[str] = []
    for item in raw_items:
        if not isinstance(item, str):
            raise ValueError("cors_origins entries must be strings")
        origin = item.strip()
        if not origin:
            continue
        origins.append("*" if origin == "*" else origin.rstrip("/"))
    return origins


class _EnvBaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        del settings_cls
        if os.getenv("APP_IGNORE_ENV_FILE") == "1":
            return init_settings, env_settings, file_secret_settings
        return init_settings, env_settings, dotenv_settings, file_secret_settings


class AppSettings(_EnvBaseSettings):
    name: str = "FastAPI Starter"
    api_v1_prefix: str = "/api/v1"
    secret_key: Annotated[SecretStr, Field(min_length=32)]
    # 防止配置为立即失效或意外长期有效的 access token, 最长允许一天。
    access_token_expire_minutes: Annotated[int, Field(gt=0, le=1440)] = 30
    cors_origins: Annotated[list[str], NoDecode, Field(default_factory=list)]
    log_level: LogLevel = "INFO"

    @field_validator("api_v1_prefix")
    @classmethod
    def normalize_api_prefix(cls, value: str) -> str:
        prefix = value.strip()
        if not prefix.startswith("/"):
            prefix = f"/{prefix}"
        if len(prefix) > 1:
            prefix = prefix.rstrip("/")
        return prefix

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        return _parse_cors_origins(value)

    @field_validator("log_level", mode="before")
    @classmethod
    def normalize_log_level(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value


class DatabaseSettings(_EnvBaseSettings):
    database_url: SecretStr

    @field_validator("database_url")
    @classmethod
    def require_psycopg_url(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("postgresql+psycopg://"):
            raise ValueError(DATABASE_URL_DRIVER_ERROR)
        return value

    @property
    def url(self) -> str:
        return self.database_url.get_secret_value()


@lru_cache
def get_app_settings() -> AppSettings:
    # Pylance 无法识别 BaseSettings 的环境变量数据源, 运行时仍会校验必填配置。
    return AppSettings()  # pyright: ignore[reportCallIssue]


@lru_cache
def get_database_settings() -> DatabaseSettings:
    # Pylance 无法识别 BaseSettings 的环境变量数据源, 运行时仍会校验必填配置。
    return DatabaseSettings()  # pyright: ignore[reportCallIssue]

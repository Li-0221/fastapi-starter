from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import AppSettings, DatabaseSettings, get_database_settings
from app.main import create_app


def test_secret_key_must_have_minimum_length() -> None:
    with pytest.raises(ValidationError):
        AppSettings(secret_key="x" * 31)


@pytest.mark.parametrize("minutes", [-1, 0, 1441])
def test_access_token_expiry_must_stay_within_policy(minutes: int) -> None:
    with pytest.raises(ValidationError):
        AppSettings(secret_key="x" * 32, access_token_expire_minutes=minutes)


def test_database_url_rejects_non_postgresql_driver() -> None:
    with pytest.raises(ValidationError):
        DatabaseSettings(database_url="unsupported")


def test_application_requires_database_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_DATABASE_URL", raising=False)
    get_database_settings.cache_clear()
    try:
        with pytest.raises(ValidationError):
            create_app()
    finally:
        get_database_settings.cache_clear()


@pytest.mark.parametrize(
    ("raw_origins", "expected"),
    [
        ("", []),
        (
            "http://localhost:5173, https://app.example.com/",
            ["http://localhost:5173", "https://app.example.com"],
        ),
        ('["http://localhost:3000/"]', ["http://localhost:3000"]),
        (["*"], ["*"]),
    ],
)
def test_cors_origins_parses_comma_and_json_formats(
    raw_origins: str | list[str],
    expected: list[str],
) -> None:
    settings = AppSettings(secret_key="x" * 32, cors_origins=raw_origins)  # type: ignore[arg-type]
    assert settings.cors_origins == expected


def test_settings_normalizes_prefix_and_log_level() -> None:
    settings = AppSettings(
        secret_key="x" * 32,
        api_v1_prefix="api/v1/",
        log_level="debug",  # type: ignore[arg-type]
    )

    assert settings.api_v1_prefix == "/api/v1"
    assert settings.log_level == "DEBUG"


def test_settings_loads_dotenv_fallback_and_prefers_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "APP_SECRET_KEY=dotenv-secret-key-with-at-least-32-chars",
                "APP_NAME=FromDotEnv",
                "APP_CORS_ORIGINS=http://localhost:5173",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("APP_IGNORE_ENV_FILE", raising=False)
    monkeypatch.delenv("APP_SECRET_KEY", raising=False)
    monkeypatch.setenv("APP_NAME", "FromEnvironment")
    monkeypatch.chdir(tmp_path)

    settings = AppSettings()  # pyright: ignore[reportCallIssue]

    assert settings.secret_key.get_secret_value() == "dotenv-secret-key-with-at-least-32-chars"
    assert settings.name == "FromEnvironment"
    assert settings.cors_origins == ["http://localhost:5173"]

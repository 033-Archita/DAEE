import pytest

from app.config import ConfigurationError, Settings


def clear_settings_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("MONGO_URI", "MONGO_DATABASE", "APP_ENV", "LOG_LEVEL", "TIMEZONE", "POOL_SIZE", "LOW_WATERMARK", "LLM_PROVIDER_ORDER", "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_TIMEOUT_SECONDS", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_MODEL", "OPENROUTER_API_KEY", "OPENROUTER_MODEL", "MISTRAL_API_KEY", "MISTRAL_MODEL"):
        monkeypatch.delenv(name, raising=False)


def test_settings_load_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_settings_environment(monkeypatch)
    monkeypatch.setattr("app.config.load_dotenv", lambda: None)
    monkeypatch.setenv("MONGO_URI", "mongodb://localhost:27017/daily_curiosity")

    settings = Settings.from_environment()

    assert settings.timezone == "Asia/Kolkata"
    assert settings.pool_size == 50
    assert settings.low_watermark == 15
    assert settings.llm_provider_order == ("gemini", "openrouter", "mistral")
    assert settings.cloudflare_model == "@cf/meta/llama-3.1-8b-instruct"
    assert settings.openrouter_model == "openrouter/free"


def test_mongo_uri_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_settings_environment(monkeypatch)
    monkeypatch.setattr("app.config.load_dotenv", lambda: None)
    monkeypatch.setenv("MONGO_URI", "mongodb+srv://user:pass@cluster.mongodb.net/daily_curiosity")

    settings = Settings.from_environment()

    assert settings.mongo_uri == "mongodb+srv://user:pass@cluster.mongodb.net/daily_curiosity"
    assert settings.mongo_database == "daily_curiosity"


def test_mongo_uri_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_settings_environment(monkeypatch)
    monkeypatch.setattr("app.config.load_dotenv", lambda: None)

    with pytest.raises(ConfigurationError, match="MONGO_URI"):
        Settings.from_environment()


def test_low_watermark_must_be_smaller_than_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_settings_environment(monkeypatch)
    monkeypatch.setattr("app.config.load_dotenv", lambda: None)
    monkeypatch.setenv("MONGO_URI", "mongodb://localhost:27017/daily_curiosity")
    monkeypatch.setenv("POOL_SIZE", "15")
    monkeypatch.setenv("LOW_WATERMARK", "15")

    with pytest.raises(ConfigurationError, match="LOW_WATERMARK"):
        Settings.from_environment()


def test_non_mongo_uri_scheme_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_settings_environment(monkeypatch)
    monkeypatch.setattr("app.config.load_dotenv", lambda: None)
    monkeypatch.setenv("MONGO_URI", "redis://localhost:6379/0")

    with pytest.raises(ConfigurationError, match="mongodb"):
        Settings.from_environment()

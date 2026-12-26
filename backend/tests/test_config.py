"""Tests for config.py: bad configuration must stop the app at startup, with a clear message."""

import pytest
from pydantic import ValidationError

from config import Settings


def make(**values):
    """Settings from these values only (never the real .env)."""
    return Settings(_env_file=None, **values)


def test_defaults_match_production():
    settings = make()

    assert settings.openrouter_model == "openai/gpt-5-mini"
    assert settings.openrouter_reasoning_effort == "low"  # terraform.tfvars uses low too
    assert settings.use_s3 is False


@pytest.mark.parametrize("value", ["true", "True", "1", "yes"])
def test_use_s3_accepts_real_booleans(value, monkeypatch):
    monkeypatch.setenv("USE_S3", value)
    monkeypatch.setenv("S3_BUCKET", "bucket")

    assert make().use_s3 is True


def test_use_s3_rejects_nonsense(monkeypatch):
    monkeypatch.setenv("USE_S3", "maybe")

    with pytest.raises(ValidationError, match="use_s3"):
        make()


def test_s3_without_a_bucket_is_rejected():
    with pytest.raises(ValidationError, match="S3_BUCKET"):
        make(use_s3=True)


def test_unknown_reasoning_effort_is_rejected():
    with pytest.raises(ValidationError, match="openrouter_reasoning_effort"):
        make(openrouter_reasoning_effort="meduim")


def test_cors_origins_are_read_as_a_comma_separated_list(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example, https://b.example")

    assert make().cors_origins == ["https://a.example", "https://b.example"]


def test_secrets_are_hidden_when_printed():
    settings = make(telegram_bot_token="123456:real-looking-token")

    assert "real-looking-token" not in str(settings)
    assert "real-looking-token" not in repr(settings)
    assert settings.telegram_bot_token.get_secret_value() == "123456:real-looking-token"


def test_lambda_environment_set_by_terraform_is_valid(monkeypatch):
    # The exact variable names terraform/main.tf gives the Lambda: a renamed field would break here, not on AWS
    lambda_env = {
        "CORS_ORIGINS": "https://d123.cloudfront.net",
        "S3_BUCKET": "twin-dev-memory",
        "USE_S3": "true",
        "OPENROUTER_MODEL": "openai/gpt-5-mini",
        "OPENROUTER_REASONING_EFFORT": "medium",
        "OPENROUTER_API_KEY_PARAM": "/twin/openrouter_api_key",
        "KNOWLEDGE_BUCKET": "twin-knowledge",
        "TELEGRAM_BOT_TOKEN_PARAM": "/twin/telegram/bot_token",
        "TELEGRAM_WEBHOOK_SECRET_PARAM": "/twin/telegram/webhook_secret",
        "TELEGRAM_CHAT_ID_PARAM": "/twin/telegram/chat_id",
    }
    for name, value in lambda_env.items():
        monkeypatch.setenv(name, value)

    settings = make()

    assert settings.use_s3 is True
    assert settings.s3_bucket == "twin-dev-memory"
    assert settings.cors_origins == ["https://d123.cloudfront.net"]
    assert settings.openrouter_api_key is None  # only the parameter name is on Lambda, never the value
    assert settings.openrouter_api_key_param == "/twin/openrouter_api_key"
    assert settings.telegram_chat_id_param == "/twin/telegram/chat_id"


# --- The pretend user: only ever on a laptop -----------------------------------------


def test_there_is_no_pretend_user_by_default():
    assert make().pretend_user == ""


def test_pretend_user_on_lambda_stops_the_app(monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "twin-dev-backend")  # Lambda always sets this one

    with pytest.raises(ValidationError, match="PRETEND_USER"):
        make(pretend_user="anna", database_url="postgresql://x")


def test_pretend_user_needs_a_database():
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        make(pretend_user="anna")


# --- Sign-in --------------------------------------------------------------------------


@pytest.mark.parametrize("missing", ["auth_issuer", "auth_audience", "auth_jwks_url"])
def test_half_configured_sign_in_stops_the_app(missing):
    values = {"auth_issuer": "https://a.example", "auth_audience": "app", "auth_jwks_url": "https://a.example/jwks"}
    values[missing] = ""

    with pytest.raises(ValidationError, match="AUTH_ISSUER"):
        make(**values)


def test_the_public_keys_must_come_over_https():
    with pytest.raises(ValidationError, match="AUTH_JWKS_URL"):
        make(auth_issuer="https://a.example", auth_audience="app", auth_jwks_url="http://a.example/jwks")

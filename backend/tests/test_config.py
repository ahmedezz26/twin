"""Tests for config.py: bad configuration must stop the app at startup, with a clear message."""

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from config import Settings
from evals.run import production_model

REPO = Path(__file__).parents[2]


def make(**values):
    """Settings from these values only (never the real .env)."""
    return Settings(_env_file=None, **values)


def test_defaults_match_production():
    settings = make()

    assert settings.openrouter_model == "openai/gpt-6.1-terra-20261026"
    assert settings.openrouter_reasoning_effort == "low"  # terraform.tfvars uses low too
    assert settings.use_s3 is False


@pytest.mark.parametrize("value", ["true", "True", "1", "yes"])
def test_use_s3_accepts_real_booleans(value, monkeypatch):
    monkeypatch.setenv("USE_S3", value)
    monkeypatch.setenv("S3_BUCKET", "bucket")
    monkeypatch.setenv("DATABASE_URL_PARAM", "/twin/dev/database_url")

    assert make().use_s3 is True


def test_use_s3_rejects_nonsense(monkeypatch):
    monkeypatch.setenv("USE_S3", "maybe")

    with pytest.raises(ValidationError, match="use_s3"):
        make()


def test_s3_without_a_bucket_is_rejected():
    with pytest.raises(ValidationError, match="S3_BUCKET"):
        make(use_s3=True, database_url_param="/twin/dev/database_url")


def test_aws_without_a_database_is_rejected():
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        make(use_s3=True, s3_bucket="bucket")


def test_unknown_reasoning_effort_is_rejected():
    with pytest.raises(ValidationError, match="openrouter_reasoning_effort"):
        make(openrouter_reasoning_effort="meduim")


def test_cors_origins_are_read_as_a_comma_separated_list(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example, https://b.example")

    assert make().cors_origins == ["https://a.example", "https://b.example"]


def test_the_model_is_one_exact_version():
    """A name without a date can move to a newer version without a change on our side, and so without evals"""
    assert re.search(r"-20\d{2}-?\d{2}-?\d{2}$", make().openrouter_model)  # ...-2025-08-07 or ...-20261026
    assert production_model() == (make().openrouter_model, make().openrouter_reasoning_effort)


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
        "OPENROUTER_MODEL": "openai/gpt-6.1-terra-20261026",
        "OPENROUTER_REASONING_EFFORT": "medium",
        "OPENROUTER_API_KEY_PARAM": "/twin/openrouter_api_key",
        "KNOWLEDGE_BUCKET": "twin-knowledge",
        "DATABASE_URL_PARAM": "/twin/dev/database_url",
        "AUTH_ISSUER": "https://accounts.google.com",
        "AUTH_AUDIENCE": "client-id.apps.googleusercontent.com",
        "AUTH_JWKS_URL": "https://www.googleapis.com/oauth2/v3/certs",
        "TELEGRAM_BOT_TOKEN_PARAM": "/twin/telegram/bot_token",
        "TELEGRAM_WEBHOOK_SECRET_PARAM": "/twin/telegram/webhook_secret",
        "TELEGRAM_CHAT_ID_PARAM": "/twin/telegram/chat_id",
        "LANGFUSE_PUBLIC_KEY": "project-id",
        "LANGFUSE_SECRET_KEY_PARAM": "/twin/dev/langfuse_secret_key",
        "LANGFUSE_BASE_URL": "https://cloud.langfuse.com",
        "LANGFUSE_ENVIRONMENT": "live",
        "LANGFUSE_RELEASE": "abc1234",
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
    assert settings.uses_database is True
    assert settings.langfuse_secret_key_param == "/twin/dev/langfuse_secret_key"
    assert settings.langfuse_environment == "live"


# --- Sign-in --------------------------------------------------------------------------


def sign_in_settings(file: str) -> dict[str, str]:
    """The AUTH_* values written in compose.yaml (NAME: value) or main.tf (NAME = "value")"""
    return dict(re.findall(r'^\s*(AUTH_\w+)\s*[:=]\s*"?([^"\s]+)"?\s*$', (REPO / file).read_text(), flags=re.MULTILINE))


def test_live_and_laptop_check_sign_ins_the_same_way():
    laptop = sign_in_settings("compose.yaml")

    assert laptop.keys() == {"AUTH_ISSUER", "AUTH_AUDIENCE", "AUTH_JWKS_URL"}
    assert sign_in_settings("terraform/main.tf") == laptop


def test_the_page_signs_in_to_the_app_the_backend_expects():
    # Google writes the page's client ID into the token; with another one here, every sign-in would be refused
    button = (REPO / "frontend/components/google-button.tsx").read_text()

    assert f"'{sign_in_settings('compose.yaml')['AUTH_AUDIENCE']}'" in button


@pytest.mark.parametrize("missing", ["auth_issuer", "auth_audience", "auth_jwks_url"])
def test_half_configured_sign_in_stops_the_app(missing):
    values = {"auth_issuer": "https://a.example", "auth_audience": "app", "auth_jwks_url": "https://a.example/jwks"}
    values[missing] = ""

    with pytest.raises(ValidationError, match="AUTH_ISSUER"):
        make(**values)


def test_the_public_keys_must_come_over_https():
    with pytest.raises(ValidationError, match="AUTH_JWKS_URL"):
        make(auth_issuer="https://a.example", auth_audience="app", auth_jwks_url="http://a.example/jwks")


def test_sign_in_needs_a_database():
    values = {"auth_issuer": "https://a.example", "auth_audience": "app", "auth_jwks_url": "https://a.example/jwks"}

    with pytest.raises(ValidationError, match="DATABASE_URL"):
        make(**values)

    assert make(**values, database_url="postgresql://x").auth_audience == "app"


def test_sign_in_works_with_a_database_address_from_ssm():
    values = {"auth_issuer": "https://a.com", "auth_audience": "app", "auth_jwks_url": "https://a.com/keys"}

    assert make(**values, database_url_param="/twin/dev/database_url").uses_database

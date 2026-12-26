"""All backend configuration, in one typed and validated place.

Where values come from, highest priority first:
  1. arguments passed to Settings(...)   (tests use this)
  2. environment variables               (Terraform sets these on Lambda)
  3. the repo's .env file                (local development)
  4. the defaults below
Variable names are the field names in upper case, e.g. use_s3 <- USE_S3.
"""

from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, SecretStr, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).parent
REPO_DIR = BACKEND_DIR.parent


def _split_commas(value: Any) -> Any:
    """CORS_ORIGINS is written as "https://a.com,https://b.com" in the environment."""
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


CommaSeparated = Annotated[list[str], NoDecode, BeforeValidator(_split_commas)]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # .env also holds deploy-only variables (AWS_ACCOUNT_ID, PROJECT_NAME...)
        validate_assignment=True,  # settings.x = value is validated too (tests do this)
    )

    # OpenRouter
    openrouter_model: str = "openai/gpt-5-mini"
    openrouter_reasoning_effort: Literal["minimal", "low", "medium", "high"] = "low"  # same as production

    # Browser origins allowed to call the API
    cors_origins: CommaSeparated = ["http://localhost:3000"]

    # Conversations in PostgreSQL, when this address is set (it contains a password, so it's treated as a secret)
    database_url: SecretStr | None = None

    # Real sign-in (see auth.py): who signs the tokens, which app they are made for, and where the
    # provider publishes its public keys. All three, or none: then nobody can sign in.
    auth_issuer: str = ""
    auth_audience: str = ""
    auth_jwks_url: str = ""

    # Laptop only: act as this signed-in user when a request has no token (see auth.py)
    pretend_user: str = ""
    # Lambda always sets this variable, so it tells us where we run
    aws_lambda_function_name: str = ""

    # Otherwise conversations, and always the notification counters: local files, or S3 on Lambda
    use_s3: bool = False
    s3_bucket: str = ""
    memory_dir: Path = REPO_DIR / "memory"

    # Learned Q&A: local files, or the knowledge bucket on Lambda
    knowledge_bucket: str = ""
    knowledge_dir: Path = REPO_DIR / "knowledge"

    # Secrets: locally the value itself (.env); on Lambda only the SSM parameter NAME (*_param)
    openrouter_api_key: SecretStr | None = None
    openrouter_api_key_param: str = ""
    telegram_bot_token: SecretStr | None = None
    telegram_bot_token_param: str = ""
    telegram_chat_id: SecretStr | None = None
    telegram_chat_id_param: str = ""
    telegram_webhook_secret: SecretStr | None = None
    telegram_webhook_secret_param: str = ""

    @model_validator(mode="after")
    def _s3_needs_a_bucket(self) -> "Settings":
        if self.use_s3 and not self.s3_bucket:
            raise ValueError("USE_S3=true requires S3_BUCKET to be set")
        return self

    @model_validator(mode="after")
    def _sign_in_is_complete(self) -> "Settings":
        values = (self.auth_issuer, self.auth_audience, self.auth_jwks_url)
        if any(values) and not all(values):
            raise ValueError("AUTH_ISSUER, AUTH_AUDIENCE and AUTH_JWKS_URL must be set together")
        # Whoever can change the keys on their way to us could sign in as anyone
        if self.auth_jwks_url and not self.auth_jwks_url.startswith("https://"):
            raise ValueError("AUTH_JWKS_URL must start with https://")
        return self

    @model_validator(mode="after")
    def _pretend_user_only_on_a_laptop(self) -> "Settings":
        # Everyone would be the same user and see the same private history: better not to start at all
        if self.pretend_user and self.aws_lambda_function_name:
            raise ValueError("PRETEND_USER is for local development and must never be set on Lambda")
        if self.pretend_user and not self.database_url:
            raise ValueError("PRETEND_USER requires DATABASE_URL: only the database knows who owns a conversation")
        return self


_settings: Settings | None = None


def get_settings() -> Settings:
    """The settings, read and validated once on first use. Tests replace config._settings."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings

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
    # With its date: a name without one can move to a newer version, and nobody would run the evals
    openrouter_model: str = "openai/gpt-6.1-terra-20261026"
    openrouter_reasoning_effort: Literal["minimal", "low", "medium", "high"] = "low"  # same as production

    # Browser origins allowed to call the API
    cors_origins: CommaSeparated = ["http://localhost:3000"]

    # Real sign-in (see auth.py): who signs the tokens, which app they are made for, and where the
    # provider publishes its public keys. All three, or none: then nobody can sign in.
    auth_issuer: str = ""
    auth_audience: str = ""
    auth_jwks_url: str = ""

    # The notification counters: local files, or S3 on Lambda. Without a database, memory_dir also holds the conversations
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
    # The address contains the password. When it's set, conversations are saved in PostgreSQL
    database_url: SecretStr | None = None
    database_url_param: str = ""

    # Traces of the answers in Langfuse (see tracing.py). Off without the two keys
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr | None = None
    langfuse_secret_key_param: str = ""
    langfuse_base_url: str = "http://localhost:3000"
    langfuse_environment: str = "local"
    langfuse_release: str = ""  # the version of the code, e.g. a commit

    @property
    def uses_database(self) -> bool:
        """Are conversations saved in PostgreSQL?"""
        return bool(self.database_url or self.database_url_param)

    @model_validator(mode="after")
    def _s3_needs_a_bucket(self) -> "Settings":
        if self.use_s3 and not self.s3_bucket:
            raise ValueError("USE_S3=true requires S3_BUCKET to be set")
        return self

    @model_validator(mode="after")
    def _aws_needs_a_database(self) -> "Settings":
        # Lambda's own disk is read-only and lost with the container: fail at startup, not after the first answer
        if self.use_s3 and not self.uses_database:
            raise ValueError("USE_S3=true requires DATABASE_URL (or DATABASE_URL_PARAM): S3 doesn't hold conversations")
        return self

    @model_validator(mode="after")
    def _langfuse_has_both_keys(self) -> "Settings":
        secret_key = self.langfuse_secret_key and self.langfuse_secret_key.get_secret_value()
        secret_key = secret_key or self.langfuse_secret_key_param
        if bool(self.langfuse_public_key) != bool(secret_key):
            raise ValueError("LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY must be set together")
        return self

    @model_validator(mode="after")
    def _sign_in_is_complete(self) -> "Settings":
        values = (self.auth_issuer, self.auth_audience, self.auth_jwks_url)
        if any(values) and not all(values):
            raise ValueError("AUTH_ISSUER, AUTH_AUDIENCE and AUTH_JWKS_URL must be set together")
        # Whoever can change the keys on their way to us could sign in as anyone
        if self.auth_jwks_url and not self.auth_jwks_url.startswith("https://"):
            raise ValueError("AUTH_JWKS_URL must start with https://")
        if self.auth_issuer and not self.uses_database:
            raise ValueError(
                "Sign-in requires DATABASE_URL (or DATABASE_URL_PARAM): only the database knows who owns a conversation"
            )
        return self


_settings: Settings | None = None


def get_settings() -> Settings:
    """The settings, read and validated once on first use. Tests replace config._settings."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings

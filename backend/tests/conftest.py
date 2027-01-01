"""Shared test setup. pytest loads this file before any test module.

Safety rules for the whole suite:
- the real .env is never read, and real secrets / AWS credentials are never used
- every test gets its own Settings object (request the `settings` fixture to change it)
- any attempt to open a real network connection fails the test
"""

import os
import socket
from pathlib import Path
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from moto import mock_aws
from psycopg import sql

import config

# Must happen before any test imports server.py (it reads the settings at import, for CORS):
# settings built here never read the real .env, and secrets are explicitly empty
SAFE_DEFAULTS: dict[str, Any] = {
    "_env_file": None,
    "database_url": None,
    "database_url_param": "",
    "auth_issuer": "",
    "auth_audience": "",
    "auth_jwks_url": "",
    "use_s3": False,
    "s3_bucket": "",
    "knowledge_bucket": "",
    "langfuse_public_key": "",
    "langfuse_secret_key": None,
    "langfuse_secret_key_param": "",
    "openrouter_api_key": None,
    "openrouter_api_key_param": "",
    "telegram_bot_token": None,
    "telegram_bot_token_param": "",
    "telegram_chat_id": None,
    "telegram_chat_id_param": "",
    "telegram_webhook_secret": None,
    "telegram_webhook_secret_param": "",
}
config._settings = config.Settings(**SAFE_DEFAULTS)

# Imported only now, on purpose: server.py reads the settings while it is being imported
import knowledge
import server
import ssm_secrets
import tools
import tracing


class NetworkBlockedError(RuntimeError):
    """Raised when a test tries to reach the real network."""


def _blocked(*args, **kwargs):
    raise NetworkBlockedError("A test tried to use the real network. Mock the boundary instead.")


@pytest.fixture(autouse=True)
def settings(monkeypatch, tmp_path):
    """Runs around every test (autouse). Returns that test's Settings, so a test can change it:

    def test_something(settings):
        settings.telegram_bot_token = "fake-token"
    """
    test_settings = config.Settings(
        **SAFE_DEFAULTS,
        memory_dir=tmp_path / "memory",  # a fresh temporary folder per test
        knowledge_dir=tmp_path / "knowledge",
    )
    monkeypatch.setattr(config, "_settings", test_settings)

    # Fake AWS credentials, so boto3 can never pick up the real ones (moto accepts anything)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-north-1")

    # Module-level caches would leak state from one test into the next: start every test empty
    monkeypatch.setattr(ssm_secrets, "_cache", {})
    monkeypatch.setattr(knowledge, "_qa_cache", None)
    monkeypatch.setattr(knowledge, "_qa_cache_time", 0.0)
    monkeypatch.setattr(knowledge, "_s3_client", None)
    monkeypatch.setattr(tools, "_s3_client", None)
    monkeypatch.setattr(server, "_llm_client", None)
    monkeypatch.setattr(tracing, "_client", None)

    # Block real network connections and DNS lookups
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket.socket, "sendto", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)

    return test_settings


class FakeLLM:
    """Stands in for the OpenAI client. Returns the scripted answers in order and records every call."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []
        self.chat = self  # so server code can call fake.chat.completions.create(...)
        self.completions = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def llm(monkeypatch):
    """Install a FakeLLM; each test sets llm.answers to script what the model says."""
    fake = FakeLLM()
    monkeypatch.setattr(server, "get_llm_client", lambda: fake)
    return fake


@pytest.fixture
def client():
    return TestClient(server.app)


@pytest.fixture
def telegram(monkeypatch):
    """Fake send_telegram in both modules that use it; records texts and returns message ids."""
    sent = []

    def fake_send(text, reply_to_message_id=None):
        sent.append(text)
        return 1000 + len(sent)

    monkeypatch.setattr(tools, "send_telegram", fake_send)
    monkeypatch.setattr(server, "send_telegram", fake_send)
    return sent


@pytest.fixture
def fake_aws():
    """Everything boto3 does inside this fixture goes to moto's in-memory AWS, never the real one."""
    with mock_aws():
        yield


# --- A real PostgreSQL, for the tests that ask for the `chats` fixture ---

SERVER_URL = os.environ.get("TEST_DATABASE_SERVER", "postgresql://twin:local-only@127.0.0.1:5432")
TEST_URL = f"{SERVER_URL}/twin_test"


@pytest.fixture(scope="session")
def migrated_database():
    """An empty `twin_test` database with our tables, created by the same migrations as everywhere else."""
    try:
        admin = psycopg.connect(f"{SERVER_URL}/postgres", autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as e:
        if os.environ.get("CI"):
            raise  # in CI a missing database is a mistake, not a reason to skip
        pytest.skip(f"PostgreSQL isn't running: {e}")

    with admin:
        name = sql.Identifier("twin_test")
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("DATABASE_URL", TEST_URL)
            command.upgrade(Config(toml_file=Path(__file__).parents[1] / "pyproject.toml"), "head")
        yield
        admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(name))


@pytest.fixture
def chats(migrated_database, settings):
    """The twin switched to PostgreSQL, with empty tables. Use it to look into the database directly."""
    settings.database_url = TEST_URL
    with psycopg.connect(TEST_URL, autocommit=True) as connection:
        connection.execute("TRUNCATE conversations, sessions CASCADE")
        yield connection


@pytest.fixture
def empty_database(migrated_database):
    """The address of a database without any tables, for tests that run migrations: the others share `twin_test`"""
    with psycopg.connect(f"{SERVER_URL}/postgres", autocommit=True) as admin:
        admin.execute("DROP DATABASE IF EXISTS twin_test_migrate WITH (FORCE)")
        admin.execute("CREATE DATABASE twin_test_migrate")
        yield f"{SERVER_URL}/twin_test_migrate"
        admin.execute("DROP DATABASE twin_test_migrate WITH (FORCE)")

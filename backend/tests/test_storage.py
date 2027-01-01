"""Tests for knowledge.py (what the twin learns on Telegram) and ssm_secrets.py.

The tests of knowledge.py run twice: with PostgreSQL, which production uses, and with local files, which the evals use.
SSM uses moto, a fake AWS that runs in memory.
"""

from types import SimpleNamespace
from typing import Final

import boto3
import pytest

import knowledge
import ssm_secrets

REGION: Final = "eu-north-1"


@pytest.fixture(params=["database", "files"])
def storage(request):
    """Both places where the twin can keep what it learns"""
    if request.param == "database":
        request.getfixturevalue("chats")


@pytest.fixture
def clock(monkeypatch):
    """Controls the time knowledge.py sees, so the 60-second cache is tested without sleeping."""
    now = SimpleNamespace(value=1000.0)
    monkeypatch.setattr(knowledge, "time", SimpleNamespace(monotonic=lambda: now.value))
    return now


def learn(message_id, question, answer):
    """The twin asks on Telegram, and Ezz replies"""
    knowledge.save_pending(message_id, question)
    assert knowledge.save_reply(message_id, answer) == question


def learned():
    return [(entry["question"], entry["answer"]) for entry in knowledge.list_qa()]


# --- knowledge.py ------------------------------------------------------------------


def test_a_reply_teaches_the_twin_the_answer(storage):
    knowledge.save_pending(42, "What was your first car?")

    assert knowledge.save_reply(42, "A red Golf") == "What was your first car?"

    assert learned() == [("What was your first car?", "A red Golf")]


def test_a_second_reply_to_the_same_message_is_not_saved(storage):
    learn(42, "What was your first car?", "A red Golf")

    assert knowledge.save_reply(42, "A blue Golf") is None

    assert learned() == [("What was your first car?", "A red Golf")]


def test_a_reply_to_an_unknown_message_is_not_saved(storage):
    knowledge.save_pending(42, "What was your first car?")

    assert knowledge.save_reply(999, "A red Golf") is None

    assert learned() == []
    assert knowledge.is_pending("What was your first car?")


def test_a_question_is_pending_until_it_is_answered(storage):
    assert not knowledge.is_pending("What was your first car?")
    knowledge.save_pending(42, "What was your first car?")
    assert knowledge.is_pending(" what was your first CAR")
    assert not knowledge.is_pending("What was your second car?")

    knowledge.save_reply(42, "A red Golf")

    assert not knowledge.is_pending("What was your first car?")


def test_answers_are_listed_oldest_first_and_only_the_newest_to_each_question(storage):
    learn(1, "What was your first car?", "A red Golf")
    learn(2, "Favourite food?", "Koshari")
    learn(3, "what was your first car", "A blue Golf")

    assert learned() == [("what was your first car", "A blue Golf"), ("Favourite food?", "Koshari")]


def test_an_older_answer_stays_in_the_database(chats):
    learn(1, "What was your first car?", "A red Golf")
    learn(2, "What was your first car?", "A blue Golf")

    rows = chats.execute("SELECT answer FROM learned_answers ORDER BY id").fetchall()
    assert rows == [("A red Golf",), ("A blue Golf",)]


def test_nothing_was_learned_yet(storage):
    assert learned() == []


def test_the_twin_answers_without_what_it_learned_when_the_database_is_down(settings, capsys):
    settings.database_url = "postgresql://twin:very-secret@127.0.0.1:1/twin"  # nothing listens on port 1

    assert knowledge.list_qa() == []

    log = capsys.readouterr().out
    assert "DATABASE PROBLEM" in log
    assert "very-secret" not in log


# --- knowledge.py, the 60-second cache ---------------------------------------------


def test_answers_are_cached_for_60_seconds(storage, clock):
    assert learned() == []
    cached = knowledge._qa_cache, knowledge._qa_cache_time

    learn(1, "Q1", "A1")
    knowledge._qa_cache, knowledge._qa_cache_time = cached  # as if another Lambda container had learned it

    clock.value += 59
    assert learned() == []  # still the cached (old) list

    clock.value += 2
    assert learned() == [("Q1", "A1")]  # cache expired, read again


def test_a_new_answer_is_visible_immediately(storage, clock):
    assert learned() == []

    learn(1, "Q1", "A1")

    assert learned() == [("Q1", "A1")]  # no waiting for the cache to expire


# --- ssm_secrets.py ----------------------------------------------------------------


def test_secret_from_local_environment_wins(settings):
    settings.telegram_bot_token = "local-token"
    settings.telegram_bot_token_param = "/twin/test/telegram_bot_token"  # ignored: the local value wins

    assert ssm_secrets.get_secret("telegram_bot_token") == "local-token"


def test_secret_is_none_when_not_configured():
    assert ssm_secrets.get_secret("telegram_bot_token") is None


def test_secret_is_read_from_ssm_and_cached(fake_aws, settings):
    ssm = boto3.client("ssm", region_name=REGION)
    ssm.put_parameter(Name="/twin/test/telegram_bot_token", Value="ssm-token", Type="SecureString")
    settings.telegram_bot_token_param = "/twin/test/telegram_bot_token"

    assert ssm_secrets.get_secret("telegram_bot_token") == "ssm-token"

    # Second call must not need SSM: delete the parameter and it still works from the cache
    ssm.delete_parameter(Name="/twin/test/telegram_bot_token")
    assert ssm_secrets.get_secret("telegram_bot_token") == "ssm-token"


def test_missing_ssm_parameter_returns_none(fake_aws, settings):
    settings.telegram_bot_token_param = "/twin/test/does-not-exist"

    assert ssm_secrets.get_secret("telegram_bot_token") is None

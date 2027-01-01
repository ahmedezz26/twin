"""Tests for alerts.py: Ezz hears on Telegram when the live twin has a problem.

Telegram is the fake from conftest.py, which records what would have been sent.
"""

import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx2
import pytest
from openai import APIConnectionError, APIStatusError, APITimeoutError
from pydantic import SecretStr

import alerts
import config
import database
import server
import tools
from tests.test_auth import provider, sign_in  # noqa: F401 - provider is a fixture
from tests.test_database import DATABASE_IS_DOWN
from tests.test_stream import FakeStream, ask, chunk, text_stream

REQUEST = httpx2.Request("POST", "https://openrouter.ai/api/v1/chat/completions")


def openrouter_error(status):
    text = "the full text of the error, which can quote the visitor"
    return APIStatusError(text, response=httpx2.Response(status, request=REQUEST), body=None)


@pytest.fixture
def live(chats, settings):
    """As on AWS: only there does the twin send alerts"""
    settings.aws_lambda_function_name = "twin-dev-backend"
    return chats


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(value=1000.0)
    monkeypatch.setattr(alerts, "time", SimpleNamespace(monotonic=lambda: now.value))
    return now


@pytest.mark.parametrize(
    ("problem", "reason"),
    [
        (openrouter_error(402), "OpenRouter answered with error 402 (usually: no credit left)"),
        (openrouter_error(401), "OpenRouter answered with error 401 (the key isn't accepted)"),
        (openrouter_error(429), "OpenRouter answered with error 429 (too many requests)"),
        (openrouter_error(503), "OpenRouter answered with error 503"),
        (APITimeoutError(REQUEST), "OpenRouter took too long"),
        (APIConnectionError(request=REQUEST), "OpenRouter can't be reached"),
        (FakeStream(chunk({}, "stop")), "The AI returned an empty response"),
        (RuntimeError("internal details"), "RuntimeError"),
    ],
    ids=["no-credit", "bad-key", "too-many", "openrouter-down", "timeout", "unreachable", "empty", "unexpected"],
)
def test_ezz_hears_why_a_visitor_got_no_answer(client, llm, live, telegram, problem, reason):
    llm.answers = [problem]

    received = ask(client, "What do you do at Valeo?")

    assert received[-1][0] == "error"  # the visitor hears it too
    [message] = telegram
    assert "couldn't answer a visitor" in message
    assert reason in message
    assert "/aws/lambda/twin-dev-backend" in message  # where the details are
    for private in ("Valeo", "quote the visitor", "internal details"):
        assert private not in message


def test_the_visitor_does_not_wait_for_telegram(llm, live, telegram):
    llm.answers = [openrouter_error(402)]

    for event in server.stream_answer("Q", str(uuid.uuid4())):
        if event.event == "error":
            assert telegram == []

    assert len(telegram) == 1


def test_at_most_one_message_an_hour(client, llm, live, telegram, clock):
    llm.answers = [openrouter_error(402) for _ in range(5)]

    ask(client, "1")
    ask(client, "2")
    assert len(telegram) == 1

    alerts._last_sent.clear()  # another Lambda container, which doesn't remember the first message
    ask(client, "3")
    assert len(telegram) == 1

    an_hour_later(live, clock)
    ask(client, "4")
    ask(client, "5")
    assert len(telegram) == 2


def an_hour_later(live, clock):
    clock.value += 3601
    live.execute("UPDATE alerts SET sent_at = sent_at - interval '1 hour'")


def test_only_one_of_many_containers_sends_it(live):
    def ask_for_permission(_):
        return database.claim_alert("no answer", alerts.PAUSE)

    with ThreadPoolExecutor(10) as containers:
        allowed = list(containers.map(ask_for_permission, range(10)))

    assert allowed.count(True) == 1


def test_ezz_hears_that_chats_are_not_saved(client, llm, live, settings, telegram):
    settings.database_url = DATABASE_IS_DOWN
    llm.answers = [text_stream("I work on ACC."), text_stream("Yes.")]

    received = ask(client, "What do you do at Valeo?")
    ask(client, "Do you know Python?")

    assert received[-1][0] == "done"  # the visitor still gets the answer
    [message] = telegram
    assert "chats aren't saved" in message
    assert "Valeo" not in message and "very-secret" not in message


def test_ezz_hears_it_too_when_nobody_can_tell_who_is_signed_in(client, llm, live, telegram, provider):  # noqa: F811
    headers = sign_in(client)
    config.get_settings().database_url = SecretStr(
        DATABASE_IS_DOWN
    )  # not the `settings` fixture: `provider` replaced it
    llm.answers = [text_stream("Yes.")]

    response = client.post("/chat/stream", json={"message": "Do you know Python?"}, headers=headers)

    assert "event: done" in response.text
    [message] = telegram
    assert "chats aren't saved" in message


def test_both_problems_are_reported(client, llm, live, settings, telegram):
    settings.database_url = DATABASE_IS_DOWN
    llm.answers = [text_stream("Yes."), openrouter_error(402)]

    ask(client, "1")
    ask(client, "2")

    assert ["saved" in message for message in telegram] == [True, False]


def test_no_message_when_all_is_well(client, llm, live, telegram):
    llm.answers = [text_stream("Yes.")]

    assert ask(client, "Do you know Python?")[-1][0] == "done"

    assert telegram == []


def test_no_message_from_a_laptop(client, llm, chats, telegram):
    llm.answers = [openrouter_error(402)]

    assert ask(client, "Q")[-1][0] == "error"

    assert telegram == []


def test_no_message_when_someone_tries_to_open_another_persons_chat(client, llm, live, telegram):
    mine = "6f1c1a52-7a0e-4f0e-9a43-0d8a1e9b0f11"
    live.execute("INSERT INTO conversations (id, user_id) VALUES (%s, 'anna')", [mine])

    assert ask(client, "Q", session_id=mine)[-1][0] == "error"

    assert telegram == []


def test_a_broken_alert_never_costs_the_visitor_the_error_message(client, llm, live, monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise OSError("something with Telegram")

    monkeypatch.setattr(tools, "send_telegram", fail)
    llm.answers = [openrouter_error(402)]

    assert ask(client, "Q")[-1] == ("error", {"message": "AI credits exhausted or key limit reached"})

    assert "Alert not sent: OSError" in capsys.readouterr().out

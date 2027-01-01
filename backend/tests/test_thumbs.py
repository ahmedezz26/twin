"""Tests for the thumbs: who can rate an answer, and what Langfuse receives. All ids are invented.

Which answers come with a ticket is tested in test_tracing.py.
"""

import json
import urllib.request
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import SecretStr

import config
import thumbs
from tests.test_telegram import FakeResponse

TRACE = "0123456789abcdef0123456789abcdef"
SECRET = "sk-test-" + "0" * 32


@pytest.fixture
def scores(settings, monkeypatch):
    """Langfuse is set up. Returns what it received: one score per request"""
    keys = {"langfuse_public_key": "pk-test", "langfuse_secret_key": SecretStr(SECRET), "langfuse_environment": "test"}
    monkeypatch.setattr(config, "_settings", settings.model_copy(update=keys))
    received = []

    def urlopen(request, timeout=None):
        assert timeout is not None
        assert (request.get_method(), request.full_url.split("/api/public/")[1]) == ("POST", "scores")
        received.extend(json.loads(request.data))
        return FakeResponse({"message": "Accepted"})

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return received


def rate(client, ticket, up):
    return client.post("/feedback", json={"ticket": ticket, "up": up})


def signed(key=SECRET, algorithm="HS256", **claims):
    now = datetime.now(UTC)
    return jwt.encode({"trace": TRACE, "iat": now, "exp": now + timedelta(hours=1), **claims}, key, algorithm)


@pytest.mark.parametrize(("up", "value"), [(True, 1), (False, 0)])
def test_a_thumb_is_saved_on_the_trace_of_its_answer(client, scores, up, value):
    assert rate(client, thumbs.ticket(TRACE), up).status_code == 204

    [score] = scores
    assert datetime.now(UTC) - datetime.fromisoformat(score.pop("timestamp")) < timedelta(minutes=1)
    assert score == {
        "id": f"thumb-{TRACE}",
        "traceId": TRACE,
        "name": "visitor_thumb",
        "value": value,
        "dataType": "BOOLEAN",
        "environment": "test",
    }


def test_a_changed_mind_replaces_the_first_thumb(client, scores):
    ticket = signed(iat=datetime.now(UTC) - timedelta(minutes=5))

    rate(client, ticket, up=True)
    rate(client, ticket, up=False)

    first, second = scores
    assert second == {**first, "value": 0}  # Langfuse replaces a score only with the same id and the same time


@pytest.mark.parametrize(
    "ticket",
    [
        "nonsense",
        signed(key="someone-else-" + "0" * 32),
        signed(key="", algorithm="none"),
        signed(exp=datetime.now(UTC) - timedelta(minutes=1)),
    ],
    ids=["no ticket", "signed by someone else", "not signed", "too old"],
)
def test_a_ticket_that_is_not_ours_is_refused(client, scores, ticket):
    assert rate(client, ticket, up=False).status_code == 400
    assert scores == []


def test_without_langfuse_nothing_can_be_rated(client):
    assert rate(client, signed(), up=True).status_code == 400


def test_the_page_hears_when_langfuse_is_down(client, scores, monkeypatch, capsys):
    def urlopen(request, timeout=None):
        raise TimeoutError("something secret")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)

    assert rate(client, thumbs.ticket(TRACE), up=True).status_code == 502
    assert capsys.readouterr().out == "Thumb not saved: TimeoutError\n"

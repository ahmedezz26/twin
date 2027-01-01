"""Tests for deleting traces in Langfuse: the old ones, and those of a deleted chat.

The HTTP call (urllib.request.urlopen) is replaced by a small fake Langfuse. All ids are invented.
"""

import json
import urllib.request
from datetime import UTC, datetime, timedelta
from email.message import Message
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import SecretStr

import auth
import config
import database
import server
import trace_deletion
from tests.test_telegram import FakeResponse

CHAT = "11111111-1111-4111-8111-111111111111"


class FakeLangfuse:
    """Set .pages to the trace ids on each page: one id per step, so a trace with three steps is there three times"""

    def __init__(self):
        self.pages: list[list[str]] = [[]]
        self.searches = []
        self.deleted = []  # one list of ids per request
        self.thumbs: dict[str, int] = {}  # trace id -> how many days ago
        self.error = None

    def urlopen(self, request, timeout=None):
        assert timeout is not None, "without a timeout, a silent Langfuse would hold up the visitor"
        if self.error:
            raise self.error
        url = urlsplit(request.full_url)
        if "scores" in url.path:
            return self._scores(request.get_method(), url)
        if request.get_method() == "DELETE":
            assert url.path == "/api/public/traces"
            self.deleted.append(json.loads(request.data)["traceIds"])
            return FakeResponse({"message": "ok"})
        assert url.path == "/api/public/v2/observations"
        search = {name: values[0] for name, values in parse_qs(url.query).items()}
        self.searches.append(search)
        page = int(search.get("cursor", "0"))
        more = {"cursor": str(page + 1)} if page + 1 < len(self.pages) else {}
        return FakeResponse({"data": [{"id": "step", "traceId": trace} for trace in self.pages[page]], "meta": more})

    def _scores(self, method, url):
        """Langfuse keeps a score when its trace is deleted. One score per page, to see that all pages are read"""
        if method == "DELETE":
            del self.thumbs[url.path.removeprefix("/api/public/scores/thumb-")]
            return FakeResponse({"message": "ok"})
        search = {name: values[0] for name, values in parse_qs(url.query).items()}
        assert (url.path, search["name"]) == ("/api/public/v3/scores", "visitor_thumb")
        traces = search["traceId"].split(",") if "traceId" in search else list(self.thumbs)
        assert len(traces) <= 100  # a longer address may be refused
        oldest = days_ago(search["toTimestamp"]) if "toTimestamp" in search else 0
        found = [trace for trace in traces if self.thumbs.get(trace, -1) >= oldest]
        start = int(search.get("cursor", "0"))
        more = {"cursor": str(start + 1)} if start + 1 < len(found) else {}
        return FakeResponse({"data": [{"id": f"thumb-{trace}"} for trace in found[start : start + 1]], "meta": more})


@pytest.fixture
def langfuse(settings, monkeypatch):
    keys = {"langfuse_public_key": "pk-test", "langfuse_secret_key": SecretStr("sk-test")}
    monkeypatch.setattr(config, "_settings", settings.model_copy(update=keys))
    fake = FakeLangfuse()
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    return fake


def days_ago(text):
    return (datetime.now(UTC) - datetime.fromisoformat(text)) / timedelta(days=1)


# --- By age --------------------------------------------------------------------------


def test_old_traces_are_found_on_every_page_and_deleted_once(langfuse):
    langfuse.pages = [["a", "a", "a", "b"], [], ["b", "c"]]  # an empty page isn't the end

    assert trace_deletion.delete_older_than(25) == 3

    assert langfuse.deleted == [["a", "b", "c"]]


def test_only_traces_older_than_the_limit_are_searched(langfuse):
    langfuse.pages = [["a"], ["b"]]

    trace_deletion.delete_older_than(25)

    first, second = langfuse.searches
    assert days_ago(first["fromStartTime"]) == pytest.approx(30, abs=0.01)
    assert days_ago(first["toStartTime"]) == pytest.approx(25, abs=0.01)
    assert "sessionId" not in first
    assert second == {**first, "cursor": "1"}  # the same search, or a page could skip some


def test_nothing_old_means_no_delete_request(langfuse):
    assert trace_deletion.delete_older_than(25) == 0
    assert langfuse.deleted == []


def test_many_traces_are_deleted_in_batches(langfuse):
    langfuse.pages = [[str(number) for number in range(1001)]]

    assert trace_deletion.delete_older_than(25) == 1001

    assert [len(ids) for ids in langfuse.deleted] == [1000, 1]


def test_the_daily_job_fails_when_langfuse_does(langfuse):
    langfuse.error = TimeoutError()

    with pytest.raises(TimeoutError):  # a red job sends an email, a silent one would let old chats stay
        trace_deletion.main()


def test_the_daily_job_prints_only_a_number(langfuse, capsys):
    langfuse.pages = [["a", "b", "c"]]

    trace_deletion.main()

    assert capsys.readouterr().out == "Deleted 3 traces older than 25 days.\n"


def test_the_daily_job_says_when_it_has_no_keys(capsys):
    trace_deletion.main()  # a request would fail: conftest.py blocks the network

    assert capsys.readouterr().out == "Nothing deleted: there are no Langfuse keys.\n"


def test_old_thumbs_are_deleted_even_when_their_trace_is_gone(langfuse):
    langfuse.thumbs = {"a": 26, "b": 29, "new": 24}

    trace_deletion.delete_older_than(25)

    assert langfuse.thumbs == {"new": 24}


# --- One chat ------------------------------------------------------------------------


def test_deleting_a_chat_deletes_only_its_traces(langfuse):
    langfuse.pages = [["a", "a", "b"]]

    trace_deletion.delete_chat(CHAT)

    [search] = langfuse.searches
    assert search["sessionId"] == CHAT
    assert days_ago(search["toStartTime"]) == pytest.approx(0, abs=0.01)  # also a trace from a moment ago
    assert langfuse.deleted == [["a", "b"]]


def test_a_deleted_chat_takes_its_thumbs_along(langfuse):
    langfuse.pages = [[str(number) for number in range(150)]]
    langfuse.thumbs = {"0": 0, "149": 3, "of another chat": 1}

    trace_deletion.delete_chat(CHAT)

    assert langfuse.thumbs == {"of another chat": 1}


def test_deleting_a_chat_never_fails_and_logs_only_the_kind_of_problem(langfuse, capsys):
    langfuse.error = OSError(f"something about {CHAT}")

    trace_deletion.delete_chat(CHAT)

    assert capsys.readouterr().out == "Traces of a deleted chat not deleted: OSError\n"


def test_the_log_says_why_langfuse_refused(langfuse, capsys):
    langfuse.error = HTTPError("https://langfuse.example", 403, f"about {CHAT}", Message(), None)

    trace_deletion.delete_chat(CHAT)

    assert capsys.readouterr().out == "Traces of a deleted chat not deleted: HTTPError 403\n"


def test_a_visitor_can_delete_a_chat_while_langfuse_is_down(client, chats, langfuse, monkeypatch):
    monkeypatch.setitem(server.app.dependency_overrides, auth.current_user, lambda: "anna")
    database.save_exchange(CHAT, "Q", "A", user_id="anna")
    langfuse.error = TimeoutError()

    assert client.delete(f"/conversations/{CHAT}").status_code == 204

    assert database.list_conversations("anna") == []


def test_without_keys_deleting_a_chat_asks_nobody(capsys):
    trace_deletion.delete_chat(CHAT)

    assert capsys.readouterr().out == ""

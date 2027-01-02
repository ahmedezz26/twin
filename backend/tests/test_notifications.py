"""Tests for the two tools that notify Ahmed on Telegram, and for handle_tool_calls.

Telegram is replaced by a fake that records what *would* have been sent.
"""

import json
import uuid

import psycopg
import pytest
from openai.types.chat import ChatCompletionMessageFunctionToolCall, ChatCompletionToolMessageParam

import database
import knowledge
import tools


@pytest.fixture
def telegram(monkeypatch):
    """Fake send_telegram: records every message and returns a new message id, like Telegram does."""
    sent = []

    def fake_send(text, reply_to_message_id=None):
        sent.append(text)
        return 1000 + len(sent)  # Telegram's message id

    monkeypatch.setattr(tools, "send_telegram", fake_send)
    return sent


@pytest.fixture
def telegram_down(monkeypatch):
    """Fake send_telegram that always fails, like Telegram being unreachable."""
    monkeypatch.setattr(tools, "send_telegram", lambda text, reply_to_message_id=None: None)


@pytest.fixture
def any_domain_accepts_mail(monkeypatch):
    """Skip the DNS check (it has its own tests in test_tools.py)."""
    monkeypatch.setattr(tools, "email_domain_accepts_mail", lambda domain: True)


# --- record_unknown_question ------------------------------------------------------


def test_unknown_question_notifies_and_saves_pending(telegram):
    result = tools.record_unknown_question("session-1", "What was your first car?")

    assert result == {"status": "success"}
    assert len(telegram) == 1
    assert "What was your first car?" in telegram[0]
    # The reply to Telegram message 1001 must be matchable to this question later
    assert knowledge.save_reply(1001, "A red Golf") == "What was your first car?"


def test_unknown_question_is_truncated_before_sending(telegram):
    tools.record_unknown_question("session-1", "x" * 2000)

    assert "x" * tools.MAX_FIELD_LENGTH + "…" in telegram[0]
    assert "x" * (tools.MAX_FIELD_LENGTH + 1) not in telegram[0]


def test_empty_question_sends_nothing(telegram):
    result = tools.record_unknown_question("session-1", "   ")

    assert result["status"] == "error"
    assert telegram == []


def test_notification_limit_per_session(telegram):
    for i in range(tools.MAX_NOTIFICATIONS_PER_SESSION):
        assert tools.record_unknown_question("session-1", f"question {i}")["status"] == "success"

    result = tools.record_unknown_question("session-1", "one too many")

    assert result["status"] == "error"
    assert len(telegram) == tools.MAX_NOTIFICATIONS_PER_SESSION


def test_notification_limit_is_per_session_not_global(telegram):
    for i in range(tools.MAX_NOTIFICATIONS_PER_SESSION):
        tools.record_unknown_question("session-1", f"question {i}")

    result = tools.record_unknown_question("session-2", "a new visitor")

    assert result["status"] == "success"


def test_failed_telegram_send_does_not_use_up_the_limit(telegram_down):
    result = tools.record_unknown_question("session-1", "What was your first car?")

    assert result["status"] == "error"
    assert tools._get_notification_count("session-1", "questions") == 0


# --- The same question again (e.g. a visitor pressed Stop, then Regenerate) ------------


@pytest.mark.parametrize(
    "again", ["What was your first car?", "what was your  first car", " WHAT WAS YOUR FIRST CAR?! "]
)
def test_a_question_still_waiting_for_an_answer_is_not_sent_twice(telegram, again):
    tools.record_unknown_question("session-1", "What was your first car?")

    result = tools.record_unknown_question("session-2", again)

    assert result == {"status": "success"}  # the visitor hears the same: the question has been passed on
    assert len(telegram) == 1
    assert tools._get_notification_count("session-2", "questions") == 0


def test_a_different_question_is_still_sent(telegram):
    tools.record_unknown_question("session-1", "What was your first car?")
    tools.record_unknown_question("session-1", "What was your second car?")

    assert len(telegram) == 2


def test_a_question_can_be_sent_again_once_the_first_message_was_answered(telegram):
    tools.record_unknown_question("session-1", "What was your first car?")
    knowledge.save_reply(1001, "A red Golf")

    tools.record_unknown_question("session-1", "What was your first car?")

    assert len(telegram) == 2


def test_a_question_that_could_not_be_sent_is_tried_again(telegram_down, monkeypatch):
    tools.record_unknown_question("session-1", "What was your first car?")
    monkeypatch.setattr(tools, "send_telegram", lambda text, reply_to_message_id=None: 1001)

    assert tools.record_unknown_question("session-1", "What was your first car?") == {"status": "success"}


# --- record_user_details ----------------------------------------------------------


def test_contact_details_are_sent(telegram, any_domain_accepts_mail):
    result = tools.record_user_details("session-1", email="recruiter@company.com", name="Sam", notes="ADAS role")

    assert result == {"status": "success"}
    assert "recruiter@company.com" in telegram[0]
    assert "Sam" in telegram[0]
    assert "ADAS role" in telegram[0]


def test_invalid_email_sends_nothing(telegram, any_domain_accepts_mail):
    result = tools.record_user_details("session-1", email="not-an-email")

    assert result["status"] == "error"
    assert telegram == []


def test_email_domain_without_mail_sends_nothing(telegram, monkeypatch):
    monkeypatch.setattr(tools, "email_domain_accepts_mail", lambda domain: False)

    result = tools.record_user_details("session-1", email="someone@invented-domain.com")

    assert result["status"] == "error"
    assert telegram == []


def test_many_questions_never_block_a_contact(telegram, any_domain_accepts_mail):
    # Found while reading test chats: after three open questions, a recruiter's email address was refused
    for i in range(tools.MAX_NOTIFICATIONS_PER_SESSION):
        tools.record_unknown_question("session-1", f"question {i}")

    result = tools.record_user_details("session-1", email="recruiter@company.com")

    assert result == {"status": "success"}
    assert "recruiter@company.com" in telegram[-1]


def test_contact_details_have_their_own_limit(telegram, any_domain_accepts_mail):
    for i in range(tools.MAX_NOTIFICATIONS_PER_SESSION):
        assert tools.record_user_details("session-1", email=f"recruiter{i}@company.com") == {"status": "success"}

    assert tools.record_user_details("session-1", email="one.too.many@company.com")["status"] == "error"
    assert len(telegram) == tools.MAX_NOTIFICATIONS_PER_SESSION
    assert tools.record_unknown_question("session-1", "still allowed") == {"status": "success"}


# --- handle_tool_calls ------------------------------------------------------------


def fake_tool_call(name, arguments, call_id="call-1"):
    """A tool call exactly as the OpenAI SDK returns it (the real type, so the fake can't drift from it)."""
    return ChatCompletionMessageFunctionToolCall.model_validate(
        {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}
    )


def result_of(message: ChatCompletionToolMessageParam) -> dict[str, str]:
    """The tool result inside a tool message (handle_tool_calls always puts a JSON string there)."""
    content = message["content"]
    assert isinstance(content, str)
    result: dict[str, str] = json.loads(content)
    return result


def test_tool_call_runs_the_tool_and_returns_a_tool_message(telegram):
    call = fake_tool_call("record_unknown_question", json.dumps({"question": "Favourite food?"}))

    [message] = tools.handle_tool_calls([call], "session-1")

    assert message["role"] == "tool"
    assert message["tool_call_id"] == "call-1"
    assert result_of(message) == {"status": "success"}


def test_unknown_tool_returns_an_error_instead_of_crashing():
    [message] = tools.handle_tool_calls([fake_tool_call("delete_everything", "{}")], "session-1")

    assert result_of(message)["status"] == "error"


@pytest.mark.parametrize(
    "arguments",
    ["{not json", json.dumps({"unexpected_argument": 1})],
    ids=["invalid-json", "wrong-arguments"],
)
def test_bad_tool_arguments_return_an_error_instead_of_crashing(arguments, telegram):
    [message] = tools.handle_tool_calls([fake_tool_call("record_unknown_question", arguments)], "session-1")

    assert result_of(message)["status"] == "error"
    assert telegram == []


# --- Notification counters in PostgreSQL (what production uses) ------------------------


def test_notification_limits_are_kept_in_the_database(telegram, any_domain_accepts_mail, chats, settings):
    session, other = str(uuid.uuid4()), str(uuid.uuid4())

    for i in range(tools.MAX_NOTIFICATIONS_PER_SESSION):
        assert tools.record_unknown_question(session, f"question {i}")["status"] == "success"
    assert tools.record_unknown_question(session, "one too many")["status"] == "error"
    assert tools.record_user_details(session, email="recruiter@company.com")["status"] == "success"
    assert tools.record_unknown_question(other, "a new visitor")["status"] == "success"

    rows = chats.execute("SELECT conversation_id::text, kind, sent FROM notifications").fetchall()
    assert set(rows) == {(session, "questions", 3), (session, "contacts", 1), (other, "questions", 1)}
    assert not settings.memory_dir.exists()  # no files any more


def test_a_question_is_not_sent_when_the_database_is_down(telegram, settings, capsys):
    settings.database_url = "postgresql://twin:very-secret@127.0.0.1:1/twin"  # nothing listens on port 1

    # Without the counter nobody knows how many were sent, so nothing is sent: but the twin keeps talking
    [message] = tools.handle_tool_calls(
        [fake_tool_call("record_unknown_question", json.dumps({"question": "What was your first car?"}))],
        str(uuid.uuid4()),
    )

    assert result_of(message)["status"] == "error"
    assert telegram == []
    log = capsys.readouterr().out
    assert "DATABASE PROBLEM" in log
    assert "very-secret" not in log


def test_a_sent_question_counts_as_sent_when_only_the_counting_fails(telegram, chats, monkeypatch, capsys):
    def fail(*args):
        raise psycopg.OperationalError("connection to server at secret-host failed")

    monkeypatch.setattr(database, "add_notification", fail)

    result = tools.record_unknown_question(str(uuid.uuid4()), "What was your first car?")

    assert result == {"status": "success"}  # it is on Ezz's phone: saying "error" would be wrong
    assert knowledge.is_pending("What was your first car?")
    log = capsys.readouterr().out
    assert "DATABASE PROBLEM" in log
    assert "secret-host" not in log


def test_a_sent_question_counts_as_sent_when_it_could_not_be_saved(telegram, chats, monkeypatch, capsys):
    def fail(*args):
        raise psycopg.OperationalError("connection to server at secret-host failed")

    monkeypatch.setattr(database, "add_open_question", fail)

    result = tools.record_unknown_question(str(uuid.uuid4()), "What was your first car?")

    assert result == {"status": "success"}
    assert len(telegram) == 1
    log = capsys.readouterr().out
    assert "DATABASE PROBLEM" in log
    assert "secret-host" not in log


def test_custom_tool_call_returns_an_error_instead_of_crashing(telegram):
    # Found by mypy: a "custom" tool call has no .function, so the old code would raise AttributeError (a 500)
    from openai.types.chat import ChatCompletionMessageCustomToolCall

    call = ChatCompletionMessageCustomToolCall.model_validate(
        {"id": "call-1", "type": "custom", "custom": {"name": "record_unknown_question", "input": "hi"}}
    )

    [message] = tools.handle_tool_calls([call], "session-1")

    assert result_of(message)["status"] == "error"
    assert telegram == []


def test_null_arguments_from_the_model_are_handled(telegram, any_domain_accepts_mail):
    # Found by mypy: the model sends JSON, so "required" arguments can still arrive as null
    assert tools.record_user_details("session-1", email=None)["status"] == "error"
    assert tools.record_unknown_question("session-1", question=None)["status"] == "error"
    assert telegram == []

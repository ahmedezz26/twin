"""Tests for chats saved in PostgreSQL (database.py), against a real PostgreSQL.

They use their own database, `twin_test`, built from zero by the migrations: your local chats are never touched.
Start PostgreSQL with `docker compose up -d --wait database`. Without it they are skipped, except in CI.
"""

import uuid

import boto3
import psycopg
import pytest

import database
from tests.test_stream import ask, text_stream


def new_id():
    return str(uuid.uuid4())


def contents(conversation_id):
    return [message["content"] for message in database.load_conversation(conversation_id)]


# --- database.py -------------------------------------------------------------------


def test_unknown_conversation_is_empty(chats):
    assert database.load_conversation(new_id()) == []


def test_saved_exchanges_are_loaded_in_order(chats):
    chat = new_id()

    database.save_exchange(chat, "Do you know Python?", "Yes, every day.")
    database.save_exchange(chat, "And C++?", "Also.")

    messages = database.load_conversation(chat)
    assert [(m["role"], m["content"]) for m in messages] == [
        ("user", "Do you know Python?"),
        ("assistant", "Yes, every day."),
        ("user", "And C++?"),
        ("assistant", "Also."),
    ]
    assert all(m["timestamp"] for m in messages)


def test_conversations_do_not_mix(chats):
    anna, ben = new_id(), new_id()

    database.save_exchange(anna, "Anna's question", "A")
    database.save_exchange(ben, "Ben's question", "B")

    assert contents(anna) == ["Anna's question", "A"]


def test_a_new_message_moves_the_conversation_up(chats):
    older, newer = new_id(), new_id()
    database.save_exchange(older, "Q", "A")
    database.save_exchange(newer, "Q", "A")

    database.save_exchange(older, "One more", "A")

    rows = chats.execute("SELECT id FROM conversations ORDER BY updated_at DESC").fetchall()
    assert [str(row[0]) for row in rows] == [older, newer]


def last_used(chats, conversation_id, ago):
    """As if the last message of this chat was that long ago"""
    chats.execute("UPDATE conversations SET updated_at = now() - %s::interval WHERE id = %s", [ago, conversation_id])


def test_chats_not_used_for_30_days_are_deleted_with_their_messages(chats):
    old_visitor, old_anna, recent = new_id(), new_id(), new_id()
    database.save_exchange(old_visitor, "Q", "A")
    database.save_exchange(old_anna, "Q", "A", user_id="anna")
    database.save_exchange(recent, "Q", "A")
    last_used(chats, old_visitor, "30 days 1 minute")
    last_used(chats, old_anna, "30 days 1 minute")
    last_used(chats, recent, "29 days 23 hours")

    new = new_id()
    database.save_exchange(new, "Q", "A")  # any saved answer cleans up, whoever asked

    assert {str(row[0]) for row in chats.execute("SELECT id FROM conversations")} == {recent, new}
    assert {str(row[0]) for row in chats.execute("SELECT conversation_id FROM messages")} == {recent, new}


def test_notification_counters_not_used_for_30_days_are_deleted(chats):
    old, recent = new_id(), new_id()
    database.add_notification(old, "questions")
    database.add_notification(recent, "questions")
    chats.execute("UPDATE notifications SET updated_at = now() - interval '30 days' WHERE conversation_id = %s", [old])

    database.save_exchange(new_id(), "Q", "A")  # every answer cleans up

    assert database.count_notifications(old, "questions") == 0
    assert database.count_notifications(recent, "questions") == 1


def test_questions_that_stay_open_for_30_days_are_deleted(chats):
    database.add_open_question(1, "Do you ski?")
    database.add_open_question(2, "Do you swim?")
    database.add_open_question(3, "Do you sing?")
    database.answer_question(3, "Only in the car.")
    chats.execute("UPDATE open_questions SET asked_at = now() - interval '30 days' WHERE telegram_message_id = 1")
    chats.execute("UPDATE learned_answers SET answered_at = now() - interval '1 year'")

    database.save_exchange(new_id(), "Q", "A")  # every answer cleans up

    assert database.open_questions() == ["Do you swim?"]
    assert database.answer_question(1, "Yes") is None  # too late: nothing is learned from it
    assert [entry["question"] for entry in database.learned_answers()] == ["Do you sing?"]  # answers stay


def test_an_old_chat_that_is_continued_is_kept(chats):
    chat = new_id()
    database.save_exchange(chat, "Do you know Python?", "Yes, every day.")
    last_used(chats, chat, "40 days")

    database.save_exchange(chat, "And C++?", "Also.")

    assert contents(chat) == ["Do you know Python?", "Yes, every day.", "And C++?", "Also."]


def test_question_and_answer_are_saved_together_or_not_at_all(chats):
    # Make the database refuse the answer, after it has already accepted the question
    chats.execute("ALTER TABLE messages ADD CONSTRAINT no_answers CHECK (role <> 'assistant')")
    try:
        with pytest.raises(psycopg.errors.CheckViolation):
            database.save_exchange(new_id(), "Q", "A")
    finally:
        chats.execute("ALTER TABLE messages DROP CONSTRAINT no_answers")

    assert chats.execute("SELECT count(*) FROM messages").fetchone() == (0,)
    assert chats.execute("SELECT count(*) FROM conversations").fetchone() == (0,)


def test_sql_typed_by_a_visitor_is_only_text(chats):
    chat = new_id()
    attack = "'); DROP TABLE messages; --"

    database.save_exchange(chat, attack, "Nice try.")

    assert contents(chat) == [attack, "Nice try."]


def test_null_character_does_not_lose_the_exchange(chats):
    chat = new_id()

    database.save_exchange(chat, "Hello\x00there", "Hi")  # PostgreSQL's text can't hold this character

    assert contents(chat) == ["Hellothere", "Hi"]


def test_stopped_exchange_is_replaced(chats):
    chat = new_id()
    database.save_exchange(chat, "First", "Kept")
    database.save_exchange(chat, "Second", "Stopped halfway on the screen")

    database.save_exchange(chat, "Second", "The new answer", stopped_question="Second")

    assert contents(chat) == ["First", "Kept", "Second", "The new answer"]


def test_nothing_is_deleted_when_the_stopped_question_was_never_saved(chats):
    chat = new_id()
    database.save_exchange(chat, "First", "Kept")

    database.save_exchange(chat, "Second", "Answer", stopped_question="Second")

    assert contents(chat) == ["First", "Kept", "Second", "Answer"]


# --- the API with a database -------------------------------------------------------


def test_streamed_chat_is_saved_and_remembered(client, llm, chats, settings):
    llm.answers = [text_stream("I work ", "on ACC."), text_stream("Yes.")]

    chat = ask(client, "What do you do?")[-1][1]["session_id"]
    ask(client, "At Valeo?", session_id=chat)

    assert contents(chat) == ["What do you do?", "I work on ACC.", "At Valeo?", "Yes."]
    sent_to_model = [m["content"] for m in llm.calls[1]["messages"][1:-1]]  # between the prompt and the note
    assert sent_to_model == ["What do you do?", "I work on ACC.", "At Valeo?"]
    assert not settings.memory_dir.exists()  # no JSON files any more


def test_regenerate_replaces_the_stopped_answer(client, llm, chats):
    llm.answers = [text_stream("Old."), text_stream("New.")]
    chat = ask(client, "Q")[-1][1]["session_id"]

    ask(client, "Q", session_id=chat, stopped_question="Q")

    assert contents(chat) == ["Q", "New."]


# Nothing listens on port 1
DATABASE_IS_DOWN = "postgresql://twin:very-secret@127.0.0.1:1/twin"


def test_the_twin_still_answers_when_the_database_is_down(client, llm, settings, capfd):
    settings.database_url = DATABASE_IS_DOWN
    llm.answers = [text_stream("I work on ACC.")]

    received = ask(client, "What do you do?")

    assert ("token", {"text": "I work on ACC."}) in received
    assert received[-1][0] == "done"
    logs = "".join(capfd.readouterr())
    assert "database" in logs.lower()  # the owner can see it in the logs...
    assert "very-secret" not in logs  # ...but never the password
    assert not settings.memory_dir.exists()  # and nothing is quietly saved somewhere else


def test_the_answer_survives_when_the_database_goes_down_before_saving(client, llm, chats, settings, monkeypatch):
    load = database.load_conversation

    def load_and_then_the_database_goes_down(*args):
        conversation = load(*args)
        settings.database_url = DATABASE_IS_DOWN
        return conversation

    monkeypatch.setattr(database, "load_conversation", load_and_then_the_database_goes_down)
    llm.answers = [text_stream("Yes.")]

    received = ask(client, "Do you know Python?")

    assert ("token", {"text": "Yes."}) in received
    assert received[-1][0] == "done"


# --- On AWS: only the NAME of an SSM parameter is configured, and it holds the address with the password ---


def test_address_is_read_from_ssm(client, llm, chats, settings, fake_aws):
    ssm = boto3.client("ssm", region_name="eu-north-1")
    ssm.put_parameter(
        Name="/twin/test/database_url", Value=settings.database_url.get_secret_value(), Type="SecureString"
    )
    settings.database_url = None
    settings.database_url_param = "/twin/test/database_url"
    llm.answers = [text_stream("Hello.")]

    chat = ask(client, "Hi")[-1][1]["session_id"]

    assert contents(chat) == ["Hi", "Hello."]
    assert not settings.memory_dir.exists()


def test_missing_ssm_parameter_is_an_error_not_a_switch_to_files(client, llm, settings, fake_aws):
    settings.database_url_param = "/twin/test/does-not-exist"

    received = ask(client, "Hi")

    assert received[-1] == ("error", {"message": "Something went wrong, please try again"})
    assert llm.calls == []
    assert not settings.memory_dir.exists()

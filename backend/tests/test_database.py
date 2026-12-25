"""Tests for chats saved in PostgreSQL (database.py), against a real PostgreSQL.

They use their own database, `twin_test`, built from zero by the migrations: your local chats are never touched.
Start PostgreSQL with `docker compose up -d --wait database`. Without it they are skipped, except in CI.
"""

import uuid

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
    sent_to_model = [m["content"] for m in llm.calls[1]["messages"][1:]]
    assert sent_to_model == ["What do you do?", "I work on ACC.", "At Valeo?"]
    assert not settings.memory_dir.exists()  # no JSON files any more


def test_regenerate_replaces_the_stopped_answer(client, llm, chats):
    llm.answers = [text_stream("Old."), text_stream("New.")]
    chat = ask(client, "Q")[-1][1]["session_id"]

    ask(client, "Q", session_id=chat, stopped_question="Q")

    assert contents(chat) == ["Q", "New."]


def test_visitor_sees_no_details_when_the_database_is_down(client, llm, settings, capfd):
    settings.database_url = "postgresql://twin:very-secret@127.0.0.1:1/twin"  # nothing listens on port 1

    received = ask(client, "Hi")

    assert received[-1] == ("error", {"message": "Something went wrong, please try again"})
    assert "very-secret" not in "".join(capfd.readouterr())
    assert llm.calls == []  # no money spent on an answer that can't be saved

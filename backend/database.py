"""Chats saved in PostgreSQL: all the SQL of the twin is in this file.

Used when DATABASE_URL is set (docker compose sets it on the laptop); otherwise server.py keeps using files or S3.
The tables are created by the migrations in migrations/versions/.

Values are always passed separately from the SQL (the %s), never glued into it:
that way a visitor's message can only ever be text, never a command (SQL injection).
"""

from typing import Any, Literal, TypedDict

import psycopg

from config import get_settings


class StoredMessage(TypedDict):
    """One message of a conversation, as saved in the database, a local file or S3."""

    role: Literal["user", "assistant"]
    content: str
    timestamp: str


def _connect() -> psycopg.Connection[tuple[Any, ...]]:
    """A connection for one `with` block: everything in the block is saved together, or nothing if there is an error"""
    url = get_settings().database_url
    if url is None:
        raise RuntimeError("DATABASE_URL is not set")
    return psycopg.connect(url.get_secret_value(), connect_timeout=5)


def load_conversation(conversation_id: str) -> list[StoredMessage]:
    """The messages of one conversation, oldest first (empty if it doesn't exist yet)"""
    with _connect() as connection:
        rows = connection.execute(
            "SELECT role, content, created_at FROM messages WHERE conversation_id = %s ORDER BY id",
            [conversation_id],
        ).fetchall()
    return [{"role": role, "content": content, "timestamp": at.isoformat()} for role, content, at in rows]


def save_exchange(conversation_id: str, question: str, answer: str, stopped_question: str | None = None) -> None:
    """Add one question and its answer. If the visitor stopped the previous answer, this exchange replaces it."""
    with _connect() as connection:
        # A new conversation gets a row; an existing one moves to the top of the list
        connection.execute(
            "INSERT INTO conversations (id) VALUES (%s) ON CONFLICT (id) DO UPDATE SET updated_at = now()",
            [conversation_id],
        )
        if stopped_question:
            _delete_stopped(connection, conversation_id, _clean(stopped_question))
        for role, content in (("user", question), ("assistant", answer)):
            connection.execute(
                "INSERT INTO messages (conversation_id, role, content) VALUES (%s, %s, %s)",
                [conversation_id, role, _clean(content)],
            )


def _delete_stopped(connection: psycopg.Connection[tuple[Any, ...]], conversation_id: str, question: str) -> None:
    """Delete the last question and answer, but only if that is the question the visitor stopped"""
    last_two = connection.execute(
        "SELECT id, content FROM messages WHERE conversation_id = %s ORDER BY id DESC LIMIT 2",
        [conversation_id],
    ).fetchall()
    if len(last_two) == 2 and last_two[1][1] == question:
        connection.execute("DELETE FROM messages WHERE id = ANY(%s)", [[row[0] for row in last_two]])


def _clean(text: str) -> str:
    """PostgreSQL's text can hold every character except the null character"""
    return text.replace("\x00", "")

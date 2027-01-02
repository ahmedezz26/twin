"""Everything the twin saves in PostgreSQL: chats, sessions, notification counters, what it learns on Telegram
and when it sent its last alerts.

All the SQL of the twin is in this file.

Used when there is a database address: DATABASE_URL on the laptop (docker compose sets it), or an SSM parameter
on AWS (DATABASE_URL_PARAM). Otherwise server.py, tools.py and knowledge.py use local files.
The tables are created by the migrations in migrations/versions/.

Values are always passed separately from the SQL (the %s), never glued into it:
that way a visitor's message can only ever be text, never a command (SQL injection).
"""

import textwrap
from datetime import datetime, timedelta
from typing import Any, Literal, TypedDict, cast

import psycopg

from ssm_secrets import get_secret

MAX_TITLE_LENGTH = 60
# The sidebar shows the newest ones; the others stay saved until CHAT_LIFETIME is over
MAX_LISTED_CONVERSATIONS = 100
# A chat is deleted this long after its last message, for visitors and signed-in users alike. A question to Ahmed that
# is still open after this time goes too: it comes from a visitor's chat
CHAT_LIFETIME = timedelta(days=30)


class StoredMessage(TypedDict):
    """One message of a conversation, as saved in the database or a local file."""

    role: Literal["user", "assistant"]
    content: str
    timestamp: str


class ConversationSummary(TypedDict):
    """One line of the sidebar"""

    id: str
    title: str | None
    updated_at: str


class LearnedAnswer(TypedDict):
    """A question Ahmed answered on Telegram: the twin uses it in its prompt"""

    question: str
    answer: str


class NotYourConversationError(Exception):
    """The conversation belongs to someone else"""


def report_problem(what: str, error: psycopg.OperationalError) -> None:
    """For the logs. Only the kind of error and PostgreSQL's code for it: the full text can name the server and user"""
    print(f"DATABASE PROBLEM: {what} ({type(error).__name__}, code {error.sqlstate})")


def _connect() -> psycopg.Connection[tuple[Any, ...]]:
    """A connection for one `with` block: everything in the block is saved together, or nothing if there is an error"""
    url = get_secret("database_url")
    if url is None:
        raise RuntimeError("The database address is missing: set DATABASE_URL, or DATABASE_URL_PARAM on AWS")
    return psycopg.connect(url, connect_timeout=5)


def list_conversations(user_id: str) -> list[ConversationSummary]:
    """This user's conversations, newest first"""
    with _connect() as connection:
        rows = connection.execute(
            "SELECT id, title, updated_at FROM conversations WHERE user_id = %s ORDER BY updated_at DESC LIMIT %s",
            [user_id, MAX_LISTED_CONVERSATIONS],
        ).fetchall()
    return [{"id": str(id_), "title": title, "updated_at": at.isoformat()} for id_, title, at in rows]


def open_conversation(conversation_id: str, user_id: str) -> list[StoredMessage] | None:
    """The messages of this user's conversation; None if it doesn't exist or isn't theirs"""
    with _connect() as connection:
        mine = connection.execute(
            "SELECT 1 FROM conversations WHERE id = %s AND user_id = %s", [conversation_id, user_id]
        ).fetchone()
        return _messages(connection, conversation_id) if mine else None


def delete_conversation(conversation_id: str, user_id: str) -> bool:
    """Delete this user's conversation, with its messages; False if it doesn't exist or isn't theirs"""
    with _connect() as connection:
        deleted = connection.execute(
            "DELETE FROM conversations WHERE id = %s AND user_id = %s", [conversation_id, user_id]
        )
        return deleted.rowcount == 1


def claim_conversation(conversation_id: str, user_id: str) -> bool:
    """Give a conversation that was started before signing in to this user; False if it doesn't exist or isn't free"""
    with _connect() as connection:
        # Checked and changed in one step: of two users asking at the same moment, only one can get it
        claimed = connection.execute(
            "UPDATE conversations SET user_id = %s WHERE id = %s AND (user_id IS NULL OR user_id = %s)",
            [user_id, conversation_id, user_id],
        )
        return claimed.rowcount == 1


def load_conversation(conversation_id: str, user_id: str | None = None) -> list[StoredMessage]:
    """What was said before, to continue a conversation (empty if it doesn't exist yet).

    A conversation without an owner can be continued by whoever knows its random id, like before there were users.
    """
    with _connect() as connection:
        row = connection.execute("SELECT user_id FROM conversations WHERE id = %s", [conversation_id]).fetchone()
        if row and row[0] not in (None, user_id):
            raise NotYourConversationError
        return _messages(connection, conversation_id)


def _messages(connection: psycopg.Connection[tuple[Any, ...]], conversation_id: str) -> list[StoredMessage]:
    """The messages of one conversation, oldest first. The caller has checked who is asking."""
    rows = connection.execute(
        "SELECT role, content, created_at FROM messages WHERE conversation_id = %s ORDER BY id",
        [conversation_id],
    ).fetchall()
    return [{"role": role, "content": content, "timestamp": at.isoformat()} for role, content, at in rows]


def save_exchange(
    conversation_id: str,
    question: str,
    answer: str,
    stopped_question: str | None = None,
    user_id: str | None = None,
) -> None:
    """Add one question and its answer. If the visitor stopped the previous answer, this exchange replaces it."""
    with _connect() as connection:
        # A new conversation gets a row, titled after its first question; an existing one moves to the top of the list.
        # The WHERE checks the owner again: nobody writes into someone else's conversation
        saved = connection.execute(
            """
            INSERT INTO conversations (id, user_id, title) VALUES (%s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET updated_at = now()
            WHERE conversations.user_id IS NULL OR conversations.user_id = EXCLUDED.user_id
            """,
            [conversation_id, user_id, _title(question)],
        )
        if saved.rowcount == 0:
            raise NotYourConversationError
        if stopped_question:
            _delete_stopped(connection, conversation_id, _clean(stopped_question))
        for role, content in (("user", question), ("assistant", answer)):
            connection.execute(
                "INSERT INTO messages (conversation_id, role, content) VALUES (%s, %s, %s)",
                [conversation_id, role, _clean(content)],
            )
        # Everyone's old chats, with their messages. Last, so an old chat that is continued right now stays
        connection.execute("DELETE FROM conversations WHERE updated_at <= now() - %s", [CHAT_LIFETIME])
        connection.execute("DELETE FROM notifications WHERE updated_at <= now() - %s", [CHAT_LIFETIME])
        connection.execute("DELETE FROM open_questions WHERE asked_at <= now() - %s", [CHAT_LIFETIME])


def _delete_stopped(connection: psycopg.Connection[tuple[Any, ...]], conversation_id: str, question: str) -> None:
    """Delete the last question and answer, but only if that is the question the visitor stopped"""
    last_two = connection.execute(
        "SELECT id, content FROM messages WHERE conversation_id = %s ORDER BY id DESC LIMIT 2",
        [conversation_id],
    ).fetchall()
    if len(last_two) == 2 and last_two[1][1] == question:
        connection.execute("DELETE FROM messages WHERE id = ANY(%s)", [[row[0] for row in last_two]])


def _title(question: str) -> str:
    """The first question on one line, cut to fit the sidebar"""
    return textwrap.shorten(_clean(question), MAX_TITLE_LENGTH, placeholder="...")


def _clean(text: str) -> str:
    """PostgreSQL's text can hold every character except the null character"""
    return text.replace("\x00", "")


# --- Notifications: how many Telegram messages each conversation has sent (see tools.py) ---------------


def count_notifications(conversation_id: str, kind: str) -> int:
    with _connect() as connection:
        row = connection.execute(
            "SELECT sent FROM notifications WHERE conversation_id = %s AND kind = %s", [conversation_id, kind]
        ).fetchone()
    return row[0] if row else 0


def add_notification(conversation_id: str, kind: str) -> None:
    """Count one more. PostgreSQL adds it up itself, so two at the same moment are counted as two"""
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO notifications (conversation_id, kind, sent) VALUES (%s, %s, 1)
            ON CONFLICT (conversation_id, kind) DO UPDATE SET sent = notifications.sent + 1, updated_at = now()
            """,
            [conversation_id, kind],
        )


# --- What the twin learns on Telegram (see knowledge.py) ----------------------------------------------


def add_open_question(telegram_message_id: int, question: str) -> None:
    with _connect() as connection:
        connection.execute(
            "INSERT INTO open_questions (telegram_message_id, question) VALUES (%s, %s)",
            [telegram_message_id, _clean(question)],
        )


def open_questions() -> list[str]:
    """The questions that Ahmed hasn't answered yet"""
    with _connect() as connection:
        rows = connection.execute("SELECT question FROM open_questions").fetchall()
    return [question for (question,) in rows]


def answer_question(telegram_message_id: int, answer: str) -> str | None:
    """Turn the open question of this Telegram message into a learned answer. Returns the question, or None if unknown"""
    with _connect() as connection:
        # Both in one step: the question is only gone once its answer is saved
        row = connection.execute(
            """
            WITH answered AS (DELETE FROM open_questions WHERE telegram_message_id = %s RETURNING question)
            INSERT INTO learned_answers (question, answer) SELECT question, %s FROM answered RETURNING question
            """,
            [telegram_message_id, _clean(answer)],
        ).fetchone()
    return row[0] if row else None


def learned_answers() -> list[LearnedAnswer]:
    """Every answer, oldest first"""
    with _connect() as connection:
        rows = connection.execute("SELECT question, answer FROM learned_answers ORDER BY answered_at, id").fetchall()
    return [{"question": question, "answer": answer} for question, answer in rows]


# --- Alerts: when Ahmed was last told about a problem (see alerts.py) --------------------------------


def claim_alert(problem: str, pause: timedelta) -> bool:
    """May whoever asks send an alert about this problem? Of all who ask within `pause`, only the first one may"""
    with _connect() as connection:
        claimed = connection.execute(
            """
            INSERT INTO alerts (kind) VALUES (%s)
            ON CONFLICT (kind) DO UPDATE SET sent_at = now() WHERE alerts.sent_at <= now() - %s
            """,
            [problem, pause],
        )
        return claimed.rowcount == 1


# --- Sessions: who stays signed in (see auth.py). Only the hash of a token ever gets here --------------


def create_session(token_hash: bytes, user_id: str, lifetime: timedelta) -> datetime:
    """Remember who has this token. Returns when the session ends"""
    with _connect() as connection:
        connection.execute("DELETE FROM sessions WHERE expires_at <= now()")  # everyone's old ones, to keep it small
        [(expires_at,)] = connection.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + %s) RETURNING expires_at",
            [token_hash, user_id, lifetime],
        ).fetchall()
        return cast(datetime, expires_at)


def session_user(token_hash: bytes) -> str | None:
    """Whose session this is; None if there is no such session or it has ended"""
    with _connect() as connection:
        row = connection.execute(
            "SELECT user_id FROM sessions WHERE token_hash = %s AND expires_at > now()", [token_hash]
        ).fetchone()
    return row[0] if row else None


def delete_session(token_hash: bytes) -> None:
    with _connect() as connection:
        connection.execute("DELETE FROM sessions WHERE token_hash = %s", [token_hash])

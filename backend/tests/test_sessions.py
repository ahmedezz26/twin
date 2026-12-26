"""Tests for staying signed in: our own sessions, saved in PostgreSQL.

Like test_database.py they need a real PostgreSQL: `docker compose up -d --wait database`.
"""

import hashlib
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

import config
import database
from tests.test_auth import ask_for_session, bearer, make_token, provider, sign_in  # noqa: F401 - provider is a fixture
from tests.test_conversations import save
from tests.test_database import DATABASE_IS_DOWN
from tests.test_stream import ask, text_stream

INSERT = "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + interval '7 days')"

pytestmark = pytest.mark.usefixtures("provider")


def end_all_sessions(chats):
    """As if the 7 days were over"""
    chats.execute("UPDATE sessions SET expires_at = now() - interval '1 second'")


def ask_as(client, headers, message="Hi", **body):
    return client.post("/chat/stream", json={"message": message, **body}, headers=headers)


@pytest.fixture
def stop_database(chats):
    """Call it to make the database unreachable from then on"""
    return lambda: setattr(config.get_settings(), "database_url", DATABASE_IS_DOWN)


# --- The table ----------------------------------------------------------------------------


def test_the_table_takes_a_hash(chats):
    token_hash = hashlib.sha256(b"a token").digest()

    chats.execute(INSERT, [token_hash, "anna"])

    assert chats.execute("SELECT token_hash, user_id FROM sessions").fetchall() == [(token_hash, "anna")]


def test_the_table_refuses_a_token_that_was_not_hashed(chats):
    with pytest.raises(psycopg.errors.CheckViolation):
        chats.execute(INSERT, [b"the token itself, by mistake, longer than a hash", "anna"])


# --- Signing in ---------------------------------------------------------------------------


def test_a_session_lasts_seven_days(client):
    session = ask_for_session(client, make_token()).json()

    remaining = datetime.fromisoformat(session["expires_at"]) - datetime.now(UTC)
    assert timedelta(days=6, hours=23) < remaining < timedelta(days=7, minutes=1)


def test_the_database_only_knows_the_hash(client, chats):
    token = ask_for_session(client, make_token()).json()["token"]

    assert len(token) >= 43  # 256 random bits
    [(saved, user)] = chats.execute("SELECT token_hash, user_id FROM sessions").fetchall()
    assert saved == hashlib.sha256(token.encode()).digest()
    assert user == "anna"


def test_a_stolen_hash_is_useless(client, chats):
    sign_in(client)
    [(stolen,)] = chats.execute("SELECT token_hash FROM sessions").fetchall()

    assert client.get("/conversations", headers=bearer(stolen.hex())).status_code == 401


def test_every_sign_in_gets_its_own_token(client, chats):
    laptop, phone = sign_in(client), sign_in(client)

    assert laptop != phone
    for device in (laptop, phone):
        assert client.get("/conversations", headers=device).status_code == 200


def test_old_sessions_are_cleaned_up_at_the_next_sign_in(client, chats):
    sign_in(client)
    end_all_sessions(chats)

    sign_in(client, "ben")

    assert chats.execute("SELECT user_id FROM sessions").fetchall() == [("ben",)]


# --- Refused --------------------------------------------------------------------------------


@pytest.mark.parametrize("token", ["", "hello", "x" * 43])
def test_a_made_up_token_is_refused(client, token):
    response = client.get("/conversations", headers=bearer(token))

    assert response.status_code == 401
    assert response.json() == {"detail": "Please sign in again"}
    assert response.headers["www-authenticate"] == "Bearer"


def test_another_kind_of_authorization_is_refused(client):
    token = sign_in(client)["Authorization"].removeprefix("Bearer ")

    assert client.get("/conversations", headers={"Authorization": f"Basic {token}"}).status_code == 401


def test_an_expired_session_is_refused_and_never_becomes_a_visitor(client, chats, llm):
    # Otherwise a chat would silently be saved without its owner
    anna = sign_in(client)
    end_all_sessions(chats)

    assert client.get("/conversations", headers=anna).status_code == 401
    assert ask_as(client, anna).status_code == 401
    assert llm.calls == []


def test_a_signed_in_user_cannot_reach_someone_elses_chat(client):
    anna = sign_in(client)
    bens = save("ben", "Private")

    assert client.get(f"/conversations/{bens}", headers=anna).status_code == 404
    assert client.delete(f"/conversations/{bens}", headers=anna).status_code == 404
    assert len(database.load_conversation(bens, "ben")) == 2


# --- Signing out ------------------------------------------------------------------------------


def test_signing_out_ends_this_session_only(client):
    laptop, phone, ben = sign_in(client), sign_in(client), sign_in(client, "ben")

    assert client.delete("/session", headers=laptop).status_code == 204

    assert client.get("/conversations", headers=laptop).status_code == 401
    assert client.get("/conversations", headers=phone).status_code == 200
    assert client.get("/conversations", headers=ben).status_code == 200


def test_signing_out_twice_does_no_harm(client):
    anna = sign_in(client)

    assert client.delete("/session", headers=anna).status_code == 204
    assert client.delete("/session", headers=anna).status_code == 204


# --- The database is down: nobody can look up who is asking ---------------------------------------


def test_a_signed_in_user_still_gets_an_answer(client, llm, stop_database, capfd):
    anna = sign_in(client)
    stop_database()
    llm.answers = [text_stream("I work on ACC.")]

    response = ask_as(client, anna)

    assert response.status_code == 200
    assert "I work on ACC." in response.text
    assert "event: done" in response.text
    logs = "".join(capfd.readouterr())
    assert "DATABASE PROBLEM" in logs
    assert "very-secret" not in logs


def test_that_answer_is_never_saved_without_its_owner(client, llm, chats, monkeypatch):
    # The database comes back while the model is writing: we still don't know whose chat it is
    anna = sign_in(client)

    def down(token_hash):
        raise psycopg.OperationalError("down for a moment")

    monkeypatch.setattr(database, "session_user", down)
    llm.answers = [text_stream("Yes.")]

    assert "event: done" in ask_as(client, anna).text

    assert chats.execute("SELECT count(*) FROM conversations").fetchone() == (0,)


def test_history_and_sign_in_say_it_is_our_fault(client, stop_database):
    anna = sign_in(client)
    stop_database()

    # 503, not 401: the page would otherwise throw a good session away
    assert client.get("/conversations", headers=anna).status_code == 503
    assert ask_for_session(client, make_token()).status_code == 503
    assert client.delete("/session", headers=anna).status_code == 503


def test_a_visitor_needs_no_session_lookup(client, llm, monkeypatch):
    monkeypatch.setattr(database, "session_user", lambda token_hash: pytest.fail("looked up a visitor"))
    llm.answers = [text_stream("Hello.")]

    assert ask(client, "Hi")[-1][0] == "done"

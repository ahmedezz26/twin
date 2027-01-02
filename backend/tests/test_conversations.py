"""Tests for the sidebar's endpoints: list my conversations, open one, delete one.

The most important ones prove that nobody reaches a conversation that isn't theirs (IDOR).
"""

import uuid

import pytest

import auth
import database
import server
import trace_deletion
from tests.test_stream import ask, text_stream


@pytest.fixture
def anna(chats, monkeypatch):
    """Requests are made as Anna. How a token proves that is tested in test_auth.py."""
    monkeypatch.setitem(server.app.dependency_overrides, auth.current_user, lambda: "anna")


def save(user_id, question="Q", answer="A", conversation_id=None):
    conversation_id = conversation_id or str(uuid.uuid4())
    database.save_exchange(conversation_id, question, answer, user_id=user_id)
    return conversation_id


# --- List ----------------------------------------------------------------------------


def test_list_shows_only_my_conversations_newest_first(client, anna):
    first = save("anna", "What is ACC?")
    second = save("anna", "Do you know Python?")
    save("ben", "Ben's secret")
    save(None, "Someone who isn't signed in")
    save("anna", "And radar?", conversation_id=first)  # moves the first one back to the top

    response = client.get("/conversations")

    assert response.status_code == 200
    assert [(c["id"], c["title"]) for c in response.json()] == [
        (first, "What is ACC?"),
        (second, "Do you know Python?"),
    ]


def test_list_is_empty_for_a_new_user(client, anna):
    assert client.get("/conversations").json() == []


def test_long_first_question_gives_a_short_title(client, anna):
    save("anna", "Tell me\n\neverything " + "about ACC " * 50)

    [conversation] = client.get("/conversations").json()

    assert conversation["title"].startswith("Tell me everything about ACC")
    assert len(conversation["title"]) <= 60


# --- Open ----------------------------------------------------------------------------


def test_open_returns_the_messages_in_order(client, anna):
    chat = save("anna", "What is ACC?", "Adaptive Cruise Control.")

    response = client.get(f"/conversations/{chat}")

    assert response.status_code == 200
    assert [(m["role"], m["content"]) for m in response.json()["messages"]] == [
        ("user", "What is ACC?"),
        ("assistant", "Adaptive Cruise Control."),
    ]


# --- Delete --------------------------------------------------------------------------


def test_delete_removes_the_conversation_and_its_messages(client, anna, chats):
    chat = save("anna")

    assert client.delete(f"/conversations/{chat}").status_code == 204

    assert client.get(f"/conversations/{chat}").status_code == 404
    assert chats.execute("SELECT count(*) FROM messages").fetchone() == (0,)


def test_delete_also_deletes_the_traces(client, anna, monkeypatch):
    traces_deleted: list[str] = []
    monkeypatch.setattr(trace_deletion, "delete_chat", traces_deleted.append)
    chat = save("anna")

    client.delete(f"/conversations/{chat}")

    assert traces_deleted == [chat]


def test_nobody_deletes_the_traces_of_someone_elses_chat(client, anna, monkeypatch):
    traces_deleted: list[str] = []
    monkeypatch.setattr(trace_deletion, "delete_chat", traces_deleted.append)

    for not_mine in (save("ben"), save(None), str(uuid.uuid4())):
        assert client.delete(f"/conversations/{not_mine}").status_code == 404

    assert traces_deleted == []


# --- Not mine: always the same 404, so nobody can find out which ids exist ------------------


@pytest.mark.parametrize("owner", ["ben", None])
def test_a_conversation_that_is_not_mine_looks_like_it_does_not_exist(client, anna, owner):
    not_mine = save(owner, "Private")
    missing = str(uuid.uuid4())

    for method in ("GET", "DELETE"):
        response = client.request(method, f"/conversations/{not_mine}")
        assert response.status_code == 404
        assert response.json() == client.request(method, f"/conversations/{missing}").json()

    assert len(database.load_conversation(not_mine, owner)) == 2  # still there


def test_nobody_can_continue_someone_elses_conversation(client, anna, llm):
    bens = save("ben", "Private question", "Private answer")

    events = ask(client, "What did I ask before?", session_id=bens)

    assert events[-1] == ("error", {"message": "Conversation not found"})
    assert llm.calls == []  # Ben's messages never reached the model
    assert len(database.load_conversation(bens, "ben")) == 2


def test_a_visitor_without_a_user_cannot_continue_an_owned_conversation(client, chats, llm):
    annas = save("anna")

    assert ask(client, "Hi", session_id=annas)[-1] == ("error", {"message": "Conversation not found"})
    assert client.post("/chat", json={"message": "Hi", "session_id": annas}).status_code == 404
    assert llm.calls == []


def test_saving_into_someone_elses_conversation_is_refused(chats):
    bens = save("ben")

    with pytest.raises(database.NotYourConversationError):
        save("anna", conversation_id=bens)

    assert len(database.load_conversation(bens, "ben")) == 2


# --- Keep a chat that was started before signing in -------------------------------------------


def test_a_chat_started_as_a_visitor_can_be_kept_after_signing_in(client, anna):
    save("anna", "Later question")
    chat = save(None, "Asked before signing in")

    assert client.post(f"/conversations/{chat}/claim").status_code == 204
    assert client.post(f"/conversations/{chat}/claim").status_code == 204  # asking twice does no harm

    assert {c["title"] for c in client.get("/conversations").json()} == {"Later question", "Asked before signing in"}
    assert len(client.get(f"/conversations/{chat}").json()["messages"]) == 2


def test_nobody_can_take_over_someone_elses_chat(client, anna):
    bens = save("ben", "Private")
    missing = str(uuid.uuid4())

    response = client.post(f"/conversations/{bens}/claim")

    assert response.status_code == 404
    assert response.json() == client.post(f"/conversations/{missing}/claim").json()
    assert client.get("/conversations").json() == []
    assert len(database.load_conversation(bens, "ben")) == 2  # still theirs


def test_a_visitor_cannot_claim_a_chat(client, chats):
    chat = save(None)

    assert client.post(f"/conversations/{chat}/claim").status_code == 401
    assert chats.execute("SELECT user_id FROM conversations").fetchone() == (None,)


def test_a_kept_chat_is_private_from_then_on(chats):
    chat = save(None)
    assert database.claim_conversation(chat, "anna")

    with pytest.raises(database.NotYourConversationError):
        database.load_conversation(chat)  # whoever only knows its id


# --- Chatting with and without a user ---------------------------------------------------------


def test_a_users_chat_appears_in_the_list(client, anna, llm):
    llm.answers = [text_stream("Yes."), text_stream("Ten years.")]

    chat = ask(client, "Do you know Python?")[-1][1]["session_id"]
    ask(client, "Since when?", session_id=chat)

    assert [c["title"] for c in client.get("/conversations").json()] == ["Do you know Python?"]
    assert len(client.get(f"/conversations/{chat}").json()["messages"]) == 4


def test_without_a_user_chatting_works_but_the_history_is_closed(client, chats, llm):
    llm.answers = [text_stream("Hello."), text_stream("Again.")]
    chat = ask(client, "Hi")[-1][1]["session_id"]
    assert ask(client, "Hi again", session_id=chat)[-1][0] == "done"

    assert client.get("/conversations").status_code == 401
    assert client.get(f"/conversations/{chat}").status_code == 401
    assert client.delete(f"/conversations/{chat}").status_code == 401


def test_the_old_endpoint_without_an_owner_check_is_gone(client, chats):
    assert client.get(f"/conversation/{save('anna')}").status_code == 404


def test_the_browser_may_send_delete_requests(client):
    response = client.options(
        "/conversations/x", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "DELETE"}
    )

    assert response.status_code == 200

"""Tests for POST /chat/stream: the answer sent piece by piece as Server-Sent Events (SSE).

The fake LLM streams too: each scripted answer is a FakeStream, a list of small chunks.
"""

import json
import uuid

import httpx2
import pytest
from openai import APIConnectionError
from openai.types.chat import ChatCompletionChunk

import server
import status_messages

# --- Fake streamed answers -----------------------------------------------------------


def chunk(delta, finish_reason=None):
    """One piece of a streamed OpenRouter answer (real OpenAI SDK type, built from a dict).

    OpenRouter repeats the role in every piece (OpenAI itself sends it only once).
    """
    return ChatCompletionChunk.model_validate(
        {
            "id": "test",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "test-model",
            "choices": [{"index": 0, "delta": {"role": "assistant", **delta}, "finish_reason": finish_reason}],
        }
    )


class FakeStream:
    """Stands in for the SDK's Stream: yields the chunks one by one; an exception in the list is raised there."""

    def __init__(self, *chunks):
        self.chunks = chunks
        self.sent = 0
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.closed = True

    def __iter__(self):
        for item in self.chunks:
            if isinstance(item, Exception):
                raise item
            self.sent += 1
            yield item


def text_stream(*pieces):
    return FakeStream(chunk({"content": ""}), *(chunk({"content": p}) for p in pieces), chunk({}, "stop"))


def tool_stream(name, arguments, call_id="call-1"):
    """A tool request the way models really stream it: the name first, then the JSON arguments in fragments."""
    text = json.dumps(arguments)
    middle = len(text) // 2
    start = {"index": 0, "id": call_id, "type": "function", "function": {"name": name, "arguments": ""}}
    return FakeStream(
        chunk({"content": None, "tool_calls": [start]}),
        chunk({"tool_calls": [{"index": 0, "function": {"arguments": text[:middle]}}]}),
        chunk({"tool_calls": [{"index": 0, "function": {"arguments": text[middle:]}}]}),
        chunk({}, "tool_calls"),
    )


def parse_events(body):
    """SSE text -> [(event name, data), ...]"""
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n"))
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def ask(client, message="Where do you work?", **extra):
    response = client.post("/chat/stream", json={"message": message, **extra})
    assert response.status_code == 200
    return parse_events(response.text)


def names(events):
    return [name for name, _ in events]


def answer_of(events):
    return "".join(data["text"] for name, data in events if name == "token")


# --- The normal case ------------------------------------------------------------------


def test_stream_sends_a_status_then_the_words_then_done(client, llm):
    llm.answers = [text_stream("I work ", "at Acme.")]

    response = client.post("/chat/stream", json={"message": "Where do you work?"})

    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_events(response.text)
    assert names(events) == ["status", "token", "token", "done"]
    assert sorted(events[0][1]["texts"]) == sorted(status_messages.THINKING)
    assert answer_of(events) == "I work at Acme."
    uuid.UUID(events[-1][1]["session_id"])  # raises if it isn't a valid UUID


def test_each_piece_is_sent_before_the_model_has_finished(llm):
    # The whole point of streaming. Reads the generator directly: a test client only sees the finished body
    answer = text_stream("I work ", "at Acme.")
    llm.answers = [answer]

    events = server.stream_answer("Where do you work?", str(uuid.uuid4()))

    assert next(events).event == "status"
    assert llm.calls == []  # the visitor sees the status before the model is even called
    assert next(events).data == {"text": "I work "}
    assert answer.sent < len(answer.chunks)


def test_streamed_conversation_is_remembered(client, llm):
    llm.answers = [text_stream("I work ", "at Acme."), text_stream("On rockets.")]

    session_id = ask(client)[-1][1]["session_id"]
    ask(client, "On what?", session_id=session_id)

    second_call_messages = [m["content"] for m in llm.calls[1]["messages"]]
    assert "Where do you work?" in second_call_messages
    assert "I work at Acme." in second_call_messages


# --- Tools ------------------------------------------------------------------------------


def test_stream_runs_a_tool_and_tells_the_visitor(client, llm, telegram):
    llm.answers = [
        tool_stream("record_unknown_question", {"question": "What was your first car?"}),
        text_stream("I don't know yet, I've asked Ahmed."),
    ]

    events = ask(client, "What was your first car?")

    assert names(events) == ["status", "status", "token", "done"]
    assert sorted(events[1][1]["texts"]) == sorted(status_messages.TOOLS["record_unknown_question"])
    assert len(telegram) == 1
    assert "What was your first car?" in telegram[0]  # the argument fragments were joined correctly
    request, result = llm.calls[1]["messages"][-2:]
    assert request["role"] == "assistant"  # not "assistantassistant...": the role is in every piece
    assert request["tool_calls"][0]["id"] == result["tool_call_id"] == "call-1"
    assert json.loads(result["content"]) == {"status": "success", "sent": "What was your first car?"}


def test_streamed_tool_loop_is_bounded(client, llm, telegram):
    llm.answers = [tool_stream("record_unknown_question", {"question": f"q{i}"}) for i in range(server.MAX_TOOL_ROUNDS)]
    llm.answers.append(text_stream("Final answer."))

    events = ask(client, "Tell me everything")

    assert answer_of(events) == "Final answer."
    assert [call["tool_choice"] for call in llm.calls] == ["auto", "auto", "auto", "none"]


# --- Stop: the visitor stopped an answer, but the server may already have finished and saved it ---


def test_a_stopped_question_is_forgotten_even_if_it_was_already_saved(client, llm):
    llm.answers = [text_stream("I work at Acme."), text_stream("Long answer."), text_stream("Short answer.")]
    session_id = ask(client)[-1][1]["session_id"]
    ask(client, "Tell me more", session_id=session_id)

    ask(client, "Tell me more", session_id=session_id, stopped_question="Tell me more")

    third_call_messages = [m["content"] for m in llm.calls[2]["messages"][1:-1]]  # between the prompt and the note
    assert third_call_messages == ["Where do you work?", "I work at Acme.", "Tell me more"]
    saved = [m["content"] for m in server.load_conversation(session_id)]
    assert saved == ["Where do you work?", "I work at Acme.", "Tell me more", "Short answer."]


def test_stopping_before_anything_was_saved_keeps_the_earlier_conversation(client, llm):
    llm.answers = [text_stream("I work at Acme."), text_stream("On rockets.")]
    session_id = ask(client)[-1][1]["session_id"]

    ask(client, "On what?", session_id=session_id, stopped_question="Tell me more")

    assert "I work at Acme." in [m["content"] for m in llm.calls[1]["messages"]]


# --- Errors: the 200 was already sent, so they arrive as an `error` event ------------------


def test_error_halfway_sends_an_error_event_and_saves_nothing(client, llm, settings):
    request = httpx2.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    llm.answers = [FakeStream(chunk({"content": "I work "}), APIConnectionError(request=request))]

    events = ask(client)

    assert names(events) == ["status", "token", "error"]
    assert events[-1][1] == {"message": "Could not reach the AI service, please try again"}
    assert not settings.memory_dir.exists()  # half an answer never becomes part of the conversation
    assert llm.answers == []


def test_unexpected_error_does_not_leak_internal_details(client, llm):
    llm.answers = [FakeStream(RuntimeError("internal detail: s3://twin-memory-prod/key"))]

    events = ask(client)

    assert events[-1] == ("error", {"message": "Something went wrong, please try again"})


def test_empty_streamed_answer_is_an_error(client, llm):
    llm.answers = [text_stream()]

    events = ask(client)

    assert events[-1] == ("error", {"message": "The AI returned an empty response, please try again"})


def test_visitor_leaving_stops_the_model_and_saves_nothing(llm, settings):
    answer = text_stream("I work ", "at Acme.")
    llm.answers = [answer]
    events = server.stream_answer("Where do you work?", str(uuid.uuid4()))
    next(events)
    next(events)

    events.close()  # what happens when the browser disconnects

    assert answer.closed
    assert not settings.memory_dir.exists()


def test_invalid_requests_are_rejected_before_the_stream_starts(client, llm):
    assert client.post("/chat/stream", json={"message": ""}).status_code == 422
    assert client.post("/chat/stream", json={"message": "Hi", "session_id": "../escaped"}).status_code == 422
    assert llm.calls == []


# --- Status messages -------------------------------------------------------------------------


@pytest.mark.parametrize("tool_name", ["record_unknown_question", "record_user_details"])
def test_every_tool_has_its_own_status_message(tool_name):
    assert sorted(status_messages.for_tool(tool_name)) == sorted(status_messages.TOOLS[tool_name])


def test_a_tool_without_a_message_falls_back_to_thinking():
    assert sorted(status_messages.for_tool("made_up_tool")) == sorted(status_messages.THINKING)

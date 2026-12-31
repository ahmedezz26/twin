"""Tests for the traces: what Langfuse would receive for each question.

The real Langfuse library runs here, only the last step (sending) is replaced: traces stay in memory.
"""

import json
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx2
import pytest
from langfuse import Langfuse
from openai import APIConnectionError
from openai.types.chat import ChatCompletionChunk
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr, ValidationError

import config
import context
import server
import tracing
from tests.test_database import DATABASE_IS_DOWN
from tests.test_stream import FakeStream, ask, chunk, names, text_stream, tool_stream

EXPORTER = InMemorySpanExporter()


class Recorded:
    """One finished step, with the names we care about instead of OpenTelemetry's"""

    def __init__(self, span):
        self.name = span.name
        self.id = span.context.span_id
        self.trace_id = span.context.trace_id
        self.parent_id = span.parent.span_id if span.parent else None
        self.attributes = dict(span.attributes)

    def __getitem__(self, key):
        value = self.attributes.get(f"langfuse.observation.{key}")
        try:
            return json.loads(str(value))
        except ValueError:
            return value


@pytest.fixture
def traces(settings, monkeypatch):
    """Tracing switched on. Call it for the finished steps, in the order they ended"""
    # Both at once: one key alone is refused
    keys = {"langfuse_public_key": "pk-test", "langfuse_secret_key": SecretStr("sk-test")}
    monkeypatch.setattr(config, "_settings", settings.model_copy(update=keys))
    langfuse = Langfuse(public_key="pk-test", secret_key="sk-test", environment="test", span_exporter=EXPORTER)
    monkeypatch.setattr(tracing, "_client", langfuse)
    EXPORTER.clear()
    return lambda: [Recorded(span) for span in EXPORTER.get_finished_spans()]


def usage_chunk():
    """The last piece of an OpenRouter stream: no text, but what the answer cost"""
    return ChatCompletionChunk.model_validate(
        {
            "id": "gen-1",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "test-model",
            "provider": "TestProvider",
            "choices": [],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 30,
                "total_tokens": 130,
                "cost": 0.0012,
                "prompt_tokens_details": {"cached_tokens": 40},
                "completion_tokens_details": {"reasoning_tokens": 10},
            },
        }
    )


def by_name(steps, name):
    return next(step for step in steps if step.name == name)


def test_a_question_with_a_tool_is_one_complete_trace(client, llm, telegram, traces, settings):
    first = tool_stream("record_unknown_question", {"question": "Favourite toy?"})
    second = FakeStream(*text_stream("I passed ", "it on.").chunks, usage_chunk())
    llm.answers = [first, second]
    session_id = str(uuid.uuid4())

    ask(client, "What is your favourite toy?", session_id=session_id)

    steps = traces()
    assert [step.name for step in steps] == [
        "load-conversation",
        "generate-answer",
        "record_unknown_question",
        "generate-answer",
        "save-exchange",
        "answer-question",
    ]
    root = steps[-1]
    assert root["type"] == "agent"
    assert root["input"] == "What is your favourite toy?"
    assert root["output"] == "I passed it on."
    assert root["metadata.result"] == "complete"
    assert root["metadata.signed_in"] is False
    assert root["metadata.system_prompt_hash"] == context.PROMPT_HASH
    assert root["metadata.learned_answers"] == 0
    assert all(step.parent_id == root.id for step in steps[:-1])
    assert {step.attributes["session.id"] for step in steps} == {session_id}

    asked, answered = steps[1], steps[3]
    assert asked["type"] == "generation"
    assert asked["input"]["messages"][0]["role"] == "system"
    assert asked["input"]["messages"][-2] == {"role": "user", "content": "What is your favourite toy?"}
    assert [tool["function"]["name"] for tool in asked["input"]["tools"]] == [
        "record_user_details",
        "record_unknown_question",
    ]
    assert asked["output"]["role"] == "assistant"
    assert asked["output"]["tool_calls"][0]["function"]["name"] == "record_unknown_question"
    assert asked["model.name"] == settings.openrouter_model
    assert asked["model.parameters"]["reasoning_effort"] == "low"
    # The second call saw what the tool returned
    assert answered["input"]["messages"][-1]["role"] == "tool"
    assert answered["output"]["content"] == "I passed it on."
    assert answered["metadata.finish_reason"] == "stop"
    assert answered["metadata.provider"] == "TestProvider"
    assert answered["metadata.answered_by_model"] == "test-model"
    assert answered["completion_start_time"] is not None
    # Every token is counted once: cached and reasoning tokens are parts of the input and the output
    assert answered["usage_details"] == {
        "input": 60,
        "input_cached_tokens": 40,
        "output": 20,
        "output_reasoning_tokens": 10,
        "total": 130,
    }
    assert answered["cost_details"] == {"total": 0.0012}

    tool = steps[2]
    assert tool["type"] == "tool"
    assert tool["input"] == {"question": "Favourite toy?"}
    assert tool["output"] == {"status": "success", "sent": "Favourite toy?"}


def test_a_follow_up_shows_what_the_twin_remembered(client, llm, traces):
    llm.answers = [text_stream("At Acme."), text_stream("Rockets.")]
    session_id = str(uuid.uuid4())
    ask(client, "Where do you work?", session_id=session_id)
    EXPORTER.clear()

    ask(client, "On what?", session_id=session_id)

    steps = traces()
    remembered = by_name(steps, "load-conversation")["output"]
    assert [message["content"] for message in remembered] == ["Where do you work?", "At Acme."]
    assert steps[-1]["metadata.earlier_messages"] == 2


def test_a_visitor_who_leaves_ends_the_trace_with_what_they_got(llm, traces):
    llm.answers = [text_stream("I work ", "at Acme.")]
    events = server.stream_answer("Where do you work?", str(uuid.uuid4()))
    next(events)
    next(events)

    events.close()

    steps = traces()
    assert steps[-1]["output"] == "I work "
    assert steps[-1]["metadata.result"] == "stopped"
    assert by_name(steps, "generate-answer")["output"]["content"] == "I work "


def test_the_next_question_names_the_stopped_one(client, llm, traces):
    llm.answers = [text_stream("At Acme.")]

    ask(client, "Where?", stopped_question="Where do you work?")

    assert traces()[-1]["metadata.stopped_question"] == "Where do you work?"


def test_an_error_halfway_is_in_the_trace(client, llm, traces):
    request = httpx2.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    llm.answers = [FakeStream(chunk({"content": "I work "}), APIConnectionError(request=request))]

    ask(client)

    steps = traces()
    assert steps[-1]["output"] == "I work "
    assert steps[-1]["metadata.result"] == "error"
    for step in (steps[-1], by_name(steps, "generate-answer")):
        assert step["level"] == "ERROR"
        assert "APIConnectionError" in step["status_message"]


def test_an_empty_answer_is_an_error_in_the_trace(client, llm, traces):
    llm.answers = [text_stream()]

    ask(client)

    assert traces()[-1]["metadata.result"] == "error"
    assert "empty response" in traces()[-1]["status_message"]


@pytest.mark.parametrize(
    ("name", "arguments", "problem"),
    [("order_pizza", {}, "Unknown tool"), ("record_user_details", {"mail": "a@b.c"}, "Invalid arguments")],
)
def test_a_tool_that_fails_stands_out(client, llm, telegram, traces, name, arguments, problem):
    llm.answers = [tool_stream(name, arguments), text_stream("Sorry.")]

    ask(client)

    step = by_name(traces(), name)
    assert step["level"] == "WARNING"
    assert problem in step["output"]["message"]
    assert step["input"] == arguments


def test_a_database_that_is_down_is_in_the_trace(client, llm, traces):
    config.get_settings().database_url = SecretStr(DATABASE_IS_DOWN)
    llm.answers = [text_stream("At Acme.")]

    assert names(ask(client))[-1] == "done"

    steps = traces()
    assert by_name(steps, "load-conversation")["level"] == "ERROR"
    assert by_name(steps, "save-exchange")["level"] == "ERROR"
    assert "very-secret" not in str([step.attributes for step in steps])  # the password in the address
    assert steps[-1]["metadata.result"] == "complete"


def test_questions_at_the_same_time_stay_apart(llm, traces):
    llm.answers = [text_stream("Same ", "answer.") for _ in range(8)]

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: list(server.stream_answer(f"Question {i}", str(uuid.uuid4()))), range(8)))

    steps = traces()
    roots = {step.trace_id: step for step in steps if step.name == "answer-question"}
    assert len(roots) == 8
    for step in steps:
        root = roots[step.trace_id]
        assert step.attributes["session.id"] == root.attributes["session.id"]
        if step.name == "generate-answer":
            assert step["input"]["messages"][-2]["content"] == root["input"]


def test_broken_tracing_never_reaches_the_visitor(client, llm, traces, monkeypatch, capsys):
    class Broken:
        def __getattr__(self, name):
            raise RuntimeError("secret detail")

    monkeypatch.setattr(tracing, "_client", Broken())
    llm.answers = [text_stream("I work ", "at Acme.")]

    assert names(ask(client)) == ["status", "token", "token", "done"]
    assert "RuntimeError" in (log := capsys.readouterr().out)
    assert "secret detail" not in log


def test_without_keys_langfuse_is_not_even_loaded():
    # A separate Python, because this file has already loaded it. The live twin starts as fast as before
    code = "import server, sys; print([m for m in sys.modules if m.startswith(('langfuse', 'opentelemetry'))])"
    environment = {"PATH": "", "LANGFUSE_PUBLIC_KEY": "", "LANGFUSE_SECRET_KEY": ""}
    command = [sys.executable, "-c", code]
    result = subprocess.run(command, cwd=config.BACKEND_DIR, env=environment, capture_output=True, check=True)  # noqa: S603 - our own code
    assert result.stdout.decode().strip() == "[]"


def test_one_key_alone_is_refused():
    with pytest.raises(ValidationError, match="must be set together"):
        config.Settings(_env_file=None, langfuse_public_key="pk-test", langfuse_secret_key=None)
    with pytest.raises(ValidationError, match="must be set together"):
        config.Settings(_env_file=None, langfuse_public_key="", langfuse_secret_key=SecretStr("sk-test"))

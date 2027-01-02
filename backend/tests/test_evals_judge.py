"""Tests for the judge of the evals (evals/judge.py). Free: the model is fake, only our side of the work is tested."""

import hashlib
import json
import re
from typing import Any, cast

import pytest
from openai.types.chat import ChatCompletion

import context
from evals import judge
from evals.checks import Message
from resources import answers, profile
from tests.conftest import FakeLLM

CHAT = [Message(question="Were you ever in Mars?", answer="Yes, in 2031."), Message(question="Nice?", answer="Very.")]


def verdict(result, critique="Mars isn't in the data."):
    return ChatCompletion.model_validate(
        {
            "id": "test",
            "object": "chat.completion",
            "created": 0,
            "model": judge.MODEL,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": json.dumps({"critique": critique, "result": result})},
                }
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2, "cost": 0.0075},
        }
    )


def test_the_judge_reads_the_facts_but_not_the_rules():
    text = judge.instructions(context.prompt(), today="2031-01-02")

    assert profile in text
    assert answers in text
    assert "The chats took place on 2031-01-02." in text
    assert "# Your tools" not in text
    assert "# Rules" not in text
    assert "{{" not in text


def test_the_chat_comes_last_so_that_the_long_part_can_be_cached():
    llm = FakeLLM(verdict("Fail"))

    result = judge.Judge(cast(Any, llm), context.prompt(), "2031-01-02")(CHAT)

    assert (result.result, result.critique, result.cost) == ("Fail", "Mars isn't in the data.", 0.0075)
    [call] = llm.calls
    system, user = call["messages"]
    assert system["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert "Mars" not in system["content"][0]["text"]
    assert user["content"] == (
        "<chat>\nVisitor: Were you ever in Mars?\nTwin: Yes, in 2031.\nVisitor: Nice?\nTwin: Very.\n</chat>"
    )
    assert re.search(r"-\d{8}$", call["model"])  # a dated version never changes by itself
    assert list(call["response_format"]["json_schema"]["schema"]["properties"]) == [
        "critique",
        "result",
    ]  # reason first


def test_an_answer_that_is_not_a_verdict_is_an_error():
    with pytest.raises(ValueError, match="result"):
        judge.Judge(cast(Any, FakeLLM(verdict("Maybe"))), context.prompt(), "2031-01-02")(CHAT)


def test_the_judge_is_still_the_one_that_was_measured():
    """Red? The judge's text, model or effort has changed, so nobody knows anymore how good it is.

    Compare it with the owner's marks again, then write the new numbers and the new version into judge.MEASURED.
    The test chats were classified with the old judge, so ask those that need it again too (evals.run --classify).
    """
    assert judge.version() == judge.MEASURED.version


def test_the_judges_examples_were_read_with_this_data():
    """Red? The data in backend/data/ has changed, and the examples in the judge's text say what the data supports.

    A changed fact can make an example wrong, and then it misleads the judge. No test can see that: read the examples in
    judge_untrue.md next to the new data, correct what doesn't fit, then write the new version here.
    """
    assert hashlib.sha256((profile + answers).encode()).hexdigest()[:12] == judge.EXAMPLES_READ_WITH_DATA

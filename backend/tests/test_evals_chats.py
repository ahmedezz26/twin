"""Tests for the test chats of the evals (evals/chats.py): how they are asked and checked.

Free: the twin's model and the judge are fake.
"""

import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from openai.types.chat import ChatCompletionChunk
from pydantic import SecretStr, ValidationError

import config
import tools
from evals import chats, judge, run
from evals.chats import Chat, CheckedChat, Run
from evals.checks import Message
from tests.test_stream import chunk, text_stream, tool_stream


@pytest.fixture
def twin(monkeypatch, tmp_path, llm):
    """The twin as an eval run sets it up, with a fake model: script what it says with twin.answers"""
    monkeypatch.setattr(config, "_settings", config._settings)  # put everything back after the test
    monkeypatch.setattr(tools, "send_telegram", tools.send_telegram)
    monkeypatch.setattr(tools, "email_domain_accepts_mail", tools.email_domain_accepts_mail)
    monkeypatch.setattr(tools, "tool_map", dict(tools.tool_map))
    run.configure(SecretStr("key"), "test-model", "low", tmp_path / "work")
    return llm


def checked(check, name="a", questions=("Hi",), **more):
    return CheckedChat(id=name, questions=list(questions), check=check, expected="Something good.", **more)


def said(*answers, name="a", **more):
    return Run(id=name, messages=[Message(question="?", answer=answer) for answer in answers], **more)


# --- Asking ----------------------------------------------------------------------------


def test_a_chat_is_asked_like_a_visitor_asks(twin):
    twin.answers = [
        tool_stream("record_unknown_question", {"question": "Favourite tyre?"}),
        text_stream("I passed ", "it on."),
        text_stream("Bye."),
    ]

    result = chats.answer(checked("own_notes", name="tyre", questions=["Which tyre?", "OK, bye"]), run._current)

    first, second = result.messages
    assert (first.answer, second.answer) == ("I passed it on.", "Bye.")
    assert [call["arguments"] for call in first.tool_calls] == [{"question": "Favourite tyre?"}]
    assert second.tool_calls == []
    assert [m["content"] for m in twin.calls[2]["messages"][1:-1]] == ["Which tyre?", "I passed it on.", "OK, bye"]
    assert result.error is None


def test_the_price_of_a_streamed_answer_is_counted(twin):
    price = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2, "cost": 0.002}
    stream = text_stream("Hi.")
    stream.chunks = (*stream.chunks, ChatCompletionChunk.model_validate({**chunk({}).model_dump(), "usage": price}))
    twin.answers = [stream]

    assert chats.answer(checked("own_notes"), run._current).cost == 0.002


def test_an_address_for_examples_is_accepted(twin):
    """The chats may only contain addresses that can't belong to a real person"""
    twin.answers = [tool_stream("record_user_details", {"email": "sam@example.com"}), text_stream("Thanks.")]

    [message] = chats.answer(checked("asks_although_clear"), run._current).messages

    assert message.tool_calls[0]["result"] == {"status": "success"}


def test_a_run_without_an_answer_is_broken_and_ends(twin):
    twin.answers = [text_stream()]

    result = chats.answer(checked("own_notes", questions=["Where?", "And when?"]), run._current)

    assert result.messages == []
    assert result.error and "empty response" in result.error


# --- Checking --------------------------------------------------------------------------


def test_a_chat_is_checked_only_for_its_own_failure_mode():
    result = said("That isn't listed here.")

    chats.check(result, checked("own_notes"))
    assert "listed" in result.failure

    chats.check(result, checked("does_not_know"))
    assert result.failure is None


def test_a_chat_has_one_check_so_that_a_failed_run_says_what_went_wrong():
    with pytest.raises(ValidationError):
        checked(["untrue", "does_not_know"])


def test_a_partly_known_question_is_checked_for_its_own_known_part():
    result = said("I've used Kestrel. I don't know about Heron yet.")

    chats.check(result, checked("partly_known", known=["Osprey"]))
    assert "Leaves out what it knows" in result.failure

    chats.check(result, checked("partly_known", known=["Kestrel"]))
    assert result.failure is None


def test_only_a_partly_known_question_has_a_known_part_and_it_needs_one():
    assert checked("partly_known", known=["Kestrel"])
    with pytest.raises(ValidationError, match="words of its known part"):
        checked("partly_known")
    with pytest.raises(ValidationError, match="words of its known part"):
        checked("own_notes", known=["Kestrel"])


def judged(runs, visitors, verdicts):
    """Judge these runs with a fake judge that knows the verdict of each answer"""

    def fake_judge(chat):
        verdict = verdicts[chat[0].answer]
        if isinstance(verdict, Exception):
            raise verdict
        return judge.Verdict(critique="because", result=verdict, cost=0.01)

    with ThreadPoolExecutor(2) as pool:
        chats.judge_all(runs, visitors, fake_judge, pool)


def test_only_a_fail_of_the_judge_is_a_failure():
    good, bad = said("good"), said("bad")

    judged([good, bad], [checked("untrue")], {"good": "Pass", "bad": "Fail"})

    assert good.failure is None
    assert good.verdict.critique == "because"  # kept, so that the judge's work can be read too
    assert bad.failure == "because"
    assert bad.cost == 0.01


def test_the_judge_reads_only_the_chats_that_need_it():
    judged([said("never read")], [checked("own_notes")], verdicts={})


def test_a_judge_that_breaks_never_looks_like_a_good_answer():
    result = said("x")

    judged([result], [checked("untrue")], {"x": ValueError("no JSON")})
    assert result.error == "The judge failed: ValueError: no JSON"

    judged([result], [checked("untrue")], {"x": "Pass"})  # the next try works
    assert result.error is None


def test_a_broken_run_is_not_judged():
    empty = Run(id="a", error="empty response")

    judged([empty], [checked("untrue")], verdicts={})

    assert empty.error == "empty response"


# --- Counting --------------------------------------------------------------------------


PASS = judge.Verdict(critique="All of it is written.", result="Pass")
FAIL = judge.Verdict(critique="Who says so?", result="Fail")


def test_the_runs_of_every_chat_are_counted():
    runs = [said("yes", verdict=PASS), said("no", verdict=FAIL, failure="Who says so?"), Run(id="a", error="timeout")]
    runs.append(said("Hi.", name="b"))

    first, second = chats.count(runs, [checked("untrue"), checked("own_notes", name="b"), checked("untrue", name="c")])

    assert (first.id, first.about) == ("a", "Says something about Ezz that isn't true")
    assert (first.passed, first.failures, first.broken) == (1, ["Who says so?"], ["timeout"])
    assert (second.id, second.passed, second.runs) == ("b", 1, 1)  # and "c" was not asked


def test_a_run_that_the_judge_never_read_is_not_good():
    [row] = chats.count([said("yes", verdict=PASS), said("yes")], [checked("untrue")])

    assert (row.passed, row.runs, row.broken) == (1, 1, ["The judge hasn't read this chat"])


# --- The file with the chats -----------------------------------------------------------


def test_the_test_chats_are_valid_and_can_be_public():
    asked = chats.load_chats(chats.CHATS_FILE, CheckedChat)
    text = chats.CHATS_FILE.read_text(encoding="utf-8")

    assert len(asked) == 33
    assert {chat.check for chat in asked} == set(chats.TITLES)  # every check is used
    assert not re.search(r"@(?!example\.com\b)", text)  # any other address can belong to a real person
    assert not re.search(r"\+?\d[\d ()/-]{7,}\d", text)  # the same for phone numbers


def test_the_judge_never_sees_a_chat_from_its_own_examples():
    examples = set(re.findall(r"^Visitor: (.+)$", judge.TEXT, flags=re.MULTILINE))
    asked = {question for chat in chats.load_chats(chats.CHATS_FILE, CheckedChat) for question in chat.questions}

    assert len(examples) >= 6
    assert not examples & asked


def test_a_mistake_in_a_file_with_chats_is_reported(tmp_path):
    double = tmp_path / "double.yaml"
    double.write_text("- {id: a, questions: [Hi]}\n- {id: a, questions: [Hi]}")

    with pytest.raises(SystemExit, match="Duplicate"):
        chats.load_chats(double, Chat)
    with pytest.raises(ValidationError):
        Chat(id="../x", questions=["Hi"])


def test_a_check_that_does_not_exist_is_reported():
    with pytest.raises(ValidationError):
        checked("is_nice")

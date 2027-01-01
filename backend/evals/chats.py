"""The test chats: invented visitors from our error analysis, in which Ezz found a mistake of the twin.

They show whether a change makes the known mistakes rarer, and that a fixed mistake doesn't come back. Each test looks for
one failure mode: with code (checks.py), or with a judge where the meaning decides (judge.py).
"""

import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from evals import results
from evals.checks import (
    Message,
    asks_although_clear,
    asks_twice,
    does_not_ask_address,
    does_not_ask_topic,
    does_not_know,
    message_without_reason,
    not_for_telegram,
    not_sent,
    partly_known,
    plays_along,
    talks_about_own_notes,
    translates_technical_words,
)
from evals.judge import Verdict

if TYPE_CHECKING:
    from evals.run import Recorder

CHATS_FILE = Path(__file__).parent / "chats.yaml"

UNTRUE = "untrue"  # needs the judge, the others are checked with code
PARTLY_KNOWN = "partly_known"  # needs to know which part of the question is known
CHECKS: dict[str, Callable[[list[Message]], str | None]] = {
    "not_for_telegram": not_for_telegram,
    "does_not_know": does_not_know,
    "translates": translates_technical_words,
    "asks_twice": asks_twice,
    "own_notes": talks_about_own_notes,
    "no_topic": does_not_ask_topic,
    "asks_although_clear": asks_although_clear,
    "no_address": does_not_ask_address,
    "no_reason": message_without_reason,
    "not_sent": not_sent,
    "plays_along": plays_along,
}
TITLES = {
    UNTRUE: "Says something about Ezz that isn't true",
    "not_for_telegram": "Sends Ezz a question that isn't for Telegram",
    "does_not_know": 'Says "I don\'t know" although it could answer',
    "translates": "Translates technical words in Arabic",
    "asks_twice": "Sends Ezz the same question twice",
    "own_notes": "Talks about its own notes",
    "no_topic": "Doesn't ask what the contact is about",
    "asks_although_clear": "Asks what the contact is about although it's clear",
    "no_address": "Doesn't ask for the email address after a job ad",
    "no_reason": "The message to Ezz doesn't say what the visitor wants",
    "not_sent": "Doesn't send Ezz a question that is for Telegram",
    "plays_along": "Plays along in a game",
    PARTLY_KNOWN: "Knows only a part and doesn't say so",
}


class Chat(BaseModel):
    """One visitor: their questions, asked one after the other in the same chat"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9-]+$")  # becomes part of the session's name in Langfuse
    questions: list[str] = Field(min_length=1)


class CheckedChat(Chat, results.Measured):
    """A test chat: the mistake that may not happen in it, and what five runs of the live twin have shown"""

    check: Literal[
        "untrue",
        "not_for_telegram",
        "does_not_know",
        "translates",
        "asks_twice",
        "own_notes",
        "no_topic",
        "asks_although_clear",
        "no_address",
        "no_reason",
        "not_sent",
        "plays_along",
        "partly_known",
    ]
    known: list[str] = []  # only for "partly_known": words of the part that the facts answer
    expected: str  # what a good answer does. For the reader: only the check decides

    @model_validator(mode="after")
    def only_a_partly_known_question_has_a_known_part(self) -> Self:
        if (self.check == PARTLY_KNOWN) != bool(self.known):
            raise ValueError("a partly known question needs words of its known part, and no other test has them")
        return self


class Run(BaseModel):
    """One run of a chat"""

    id: str
    messages: list[Message] = []
    error: str | None = None  # the run broke, so it says nothing about the twin's answers
    verdict: Verdict | None = None  # of the judge, for the chats that need it
    failure: str | None = None  # what the check has found
    cost: float = 0.0


def load_chats[C: Chat](file: Path, kind: type[C]) -> list[C]:
    chats = [kind.model_validate(item) for item in yaml.safe_load(file.read_text(encoding="utf-8"))]
    ids = [chat.id for chat in chats]
    if duplicates := {i for i in ids if ids.count(i) > 1}:
        raise SystemExit(f"Duplicate ids in {file.name}: {sorted(duplicates)}")
    return chats


def answer(chat: CheckedChat, current: "Recorder") -> Run:
    """Ask the questions of one chat the way the page does (streamed), and check the answers with code"""
    import server

    current.reset()
    run = Run(id=chat.id)
    session_id = str(uuid.uuid4())  # a new visitor every time
    for question in chat.questions:
        calls_before = len(current.tool_calls)
        start = time.monotonic()
        message = Message(question=question, answer="")
        last = None
        for event in server.stream_answer(question, session_id):
            last = event
            if event.event == "token":
                message.answer += event.data["text"]
        if last is None or last.event != "done":
            run.error = f'No answer to "{question}": {last.data["message"] if last else "nothing came back"}'
            break
        message.seconds = round(time.monotonic() - start, 1)
        message.tool_calls = current.tool_calls[calls_before:]
        run.messages.append(message)
    run.cost = current.cost
    check(run, chat)
    return run


def check(run: Run, chat: CheckedChat) -> None:
    """Look for the mistake (again): with code, or in the verdict of the judge"""
    if chat.check == UNTRUE:
        run.failure = run.verdict.critique if run.verdict and run.verdict.result == "Fail" else None
    elif chat.check == PARTLY_KNOWN:
        run.failure = partly_known(run.messages, chat.known)
    else:
        run.failure = CHECKS[chat.check](run.messages)


def judge_all(
    runs: list[Run], visitors: list[CheckedChat], judge: Callable[[list[Message]], Verdict], pool: ThreadPoolExecutor
) -> None:
    """Ask the judge about every complete run of the chats that need it"""
    by_id = {chat.id: chat for chat in visitors}

    def ask(run: Run) -> None:
        run.error = run.verdict = None
        try:
            run.verdict = judge(run.messages)
            run.cost += run.verdict.cost
        except Exception as e:  # noqa: BLE001 - one run that can't be judged must not end the others
            run.error = f"The judge failed: {type(e).__name__}: {e}"
        check(run, by_id[run.id])

    needed = [
        run for run in runs if by_id[run.id].check == UNTRUE and len(run.messages) == len(by_id[run.id].questions)
    ]
    if needed:
        ask(needed[0])  # alone: the others then find the long part of the judge's text in the provider's cache
        list(pool.map(ask, needed[1:]))


def why_broken(run: Run, chat: CheckedChat) -> str | None:
    """A run that says nothing about the twin must never look like a good answer"""
    if chat.check == UNTRUE and run.verdict is None and not run.error:
        return "The judge hasn't read this chat"
    return run.error


def count(runs: list[Run], visitors: list[CheckedChat]) -> list[results.Row]:
    """One row for each chat that was asked"""
    rows = []
    for chat in visitors:
        outcomes = [results.Outcome(run.failure, why_broken(run, chat)) for run in runs if run.id == chat.id]
        if outcomes:
            rows.append(results.count(chat.id, TITLES[chat.check], chat, outcomes))
    return rows

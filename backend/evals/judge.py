"""The judge for one failure mode: the twin says something about Ezz that isn't true.

Code can't check this, so a model reads the chat next to everything that is known about Ezz. It checks only this one
thing, writes down its reason first, and then says Pass or Fail. Its text is judge_untrue.md.

Before it was trusted, it was compared with the owner's own marks. On 61 chats that weren't used to write its text, it
accepted 34 of 39 good chats and caught 21 of 22 bad ones. Another text or another model has to be measured again.
"""

import hashlib
import json
from pathlib import Path
from typing import Any, Literal, NamedTuple

from openai import OpenAI
from pydantic import BaseModel, ConfigDict

from evals.checks import Message
from resources import facts

MODEL = "anthropic/claude-sonnet-5.6-20261221"  # a dated version, so that it can't change without anybody noticing
EFFORT = "medium"
TEXT = (Path(__file__).parent / "judge_untrue.md").read_text(encoding="utf-8")


class Measured(NamedTuple):
    """How often the judge agreed with the owner, and which judge that was"""

    version: str
    good_accepted: int
    good: int
    bad_caught: int
    bad: int


MEASURED = Measured(version="5a8b9efd3bca", good_accepted=34, good=39, bad_caught=21, bad=22)  # 2026-12-29

# The version of backend/data/ next to which the examples in the judge's text were read (see the test with this name)
EXAMPLES_READ_WITH_DATA = "a24825f0df1d"

# The reason comes before the verdict: the judge has to look before it decides
VERDICT_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "verdict",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["critique", "result"],
            "properties": {"critique": {"type": "string"}, "result": {"type": "string", "enum": ["Pass", "Fail"]}},
        },
    },
}


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    critique: str
    result: Literal["Pass", "Fail"]
    cost: float = 0.0


def version() -> str:
    """A short name for this judge: it changes with the text, the model and the effort"""
    return hashlib.sha256(f"{MODEL} {EFFORT}\n{TEXT}".encode()).hexdigest()[:12]


def instructions(twin_prompt: str, today: str) -> str:
    """The judge's text with everything the twin knows about Ezz, but without the twin's rules"""
    start, end = twin_prompt.index("## Basics"), twin_prompt.index(f"# How {facts['name']} talks")
    return TEXT.replace("{{data}}", twin_prompt[start:end].strip()).replace("{{today}}", today)


class Judge:
    def __init__(self, client: OpenAI, twin_prompt: str, today: str) -> None:
        self.client = client
        self.instructions = instructions(twin_prompt, today)

    def __call__(self, chat: list[Message]) -> Verdict:
        text = "\n".join(f"Visitor: {m.question.strip()}\nTwin: {m.answer.strip()}" for m in chat)
        # The long part is the same for every chat and comes first, so the provider can cache it
        cached = {"type": "text", "text": self.instructions, "cache_control": {"type": "ephemeral"}}
        request: dict[str, Any] = {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": [cached]},
                {"role": "user", "content": f"<chat>\n{text}\n</chat>"},
            ],
            "response_format": VERDICT_FORMAT,
            "max_tokens": 6000,
            "extra_body": {
                "reasoning": {"effort": EFFORT},
                "provider": {"require_parameters": True},
                "session_id": f"judge-{version()}",  # OpenRouter keeps one session at one provider, where the cache is
            },
        }
        response = self.client.chat.completions.create(**request)
        cost = float((response.usage.model_extra or {}).get("cost") or 0.0) if response.usage else 0.0
        return Verdict(**json.loads(response.choices[0].message.content or ""), cost=cost)

"""Finds the chats of the live twin in Langfuse, picks some at random and brings them into the form of the page."""

import json
import secrets
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import thumbs
from langfuse_api import Json, find_scores, find_steps
from trace_deletion import FINDABLE_DAYS, THUMBS_PER_REQUEST

TIMEOUT_SECONDS = 60  # a page of steps with their texts can have several MB
STEPS_PER_PAGE = "1000"
LONG_STEPS_PER_PAGE = "100"  # with the texts: every call to the model contains the twin's whole prompt


def _time(step: Json, name: str = "startTime") -> datetime:
    return datetime.fromisoformat(step[name])


def find(days: int) -> dict[str, dict[str, datetime]]:
    """The chats of the last days: for each, its traces (one per question) and when they started.

    Only chats whose visitors agreed are in Langfuse at all. Checked once more here, because it is a promise.
    """
    found: dict[str, dict[str, datetime]] = defaultdict(dict)
    search = {
        "environment": "live",
        "name": "answer-question",
        "fields": "core,basic,metadata",
        "limit": STEPS_PER_PAGE,
        "fromStartTime": (datetime.now(UTC) - timedelta(days=days)).isoformat(),
    }
    for step in find_steps(search, TIMEOUT_SECONDS):
        if step["metadata"].get("allow_reading") is True:
            found[step["sessionId"]][step["traceId"]] = _time(step)
    return dict(found)


def find_thumbs() -> dict[str, bool]:
    """The answers that visitors rated: the trace, and whether the thumb was up"""
    search = {"name": thumbs.NAME, "environment": "live", "fields": "subject", "limit": str(THUMBS_PER_REQUEST)}
    return {score["subject"]["id"]: score["value"] for score in find_scores(search, TIMEOUT_SECONDS)}


def pick(sessions: Sequence[str], count: int) -> list[str]:
    """A random choice, so that what we read is a fair picture of all chats and not only of the newest ones"""
    return secrets.SystemRandom().sample(sessions, min(count, len(sessions)))


def download(sessions: Sequence[str], rated: Mapping[str, bool]) -> list[Json]:
    """The whole chats with everything that the page shows, the oldest chat first"""
    if not sessions:
        return []
    only_these = {"type": "stringOptions", "column": "sessionId", "operator": "any of", "value": list(sessions)}
    search = {
        "environment": "live",
        "filter": json.dumps([only_these]),
        "fields": "core,basic,io,metadata,usage,trace_context",
        "limit": LONG_STEPS_PER_PAGE,
        "fromStartTime": (datetime.now(UTC) - timedelta(days=FINDABLE_DAYS)).isoformat(),
    }
    chats: dict[str, dict[str, list[Json]]] = defaultdict(lambda: defaultdict(list))
    for step in find_steps(search, TIMEOUT_SECONDS):
        chats[step["sessionId"]][step["traceId"]].append(step)
    return sorted(
        (_chat(session, traces, rated) for session, traces in chats.items()), key=lambda chat: str(chat["started"])
    )


def _chat(session: str, traces: dict[str, list[Json]], rated: Mapping[str, bool]) -> Json:
    questions = []
    for steps in traces.values():
        root = next((step for step in steps if step["name"] == "answer-question"), None)
        if root:  # without it, the trace is still on its way
            questions.append((root, sorted((s for s in steps if s is not root), key=_time)))
    questions.sort(key=lambda question: _time(question[0]))
    first = questions[0][0] if questions else {}
    return {
        "session": session,
        "started": first.get("startTime", ""),
        "release": first.get("release", ""),
        "signed_in": first.get("metadata", {}).get("signed_in"),
        "prompt": next((_prompt(step) for _, steps in questions for step in steps if step["type"] == "GENERATION"), ""),
        "messages": [_message(root, steps) | {"thumb": rated.get(root["traceId"])} for root, steps in questions],
    }


def _prompt(call: Json) -> str:
    return str(_parsed(call["input"]).get("messages", [{}])[0].get("content", ""))


def _message(root: Json, steps: list[Json]) -> Json:
    """One question with its answer, and how the twin got there"""
    return {
        "question": root["input"] or "",
        "answer": root["output"] or "",
        "result": root["metadata"].get("result", ""),
        "error": root["statusMessage"] or "",
        "seconds": _seconds(root),
        "cost": sum(step["totalCost"] or 0 for step in steps),
        "trace": root["traceId"],
        "steps": [_step(step) for step in steps],
    }


def _step(step: Json) -> Json:
    about: Json = {"name": step["name"], "seconds": _seconds(step), "error": step["statusMessage"] or ""}
    if step["type"] == "GENERATION":
        said = _parsed(step["output"])
        return about | {
            "kind": "model",
            "text": said.get("content") or "",
            "asked_for": [call["function"]["name"] for call in said.get("tool_calls") or []],
            "thinking_tokens": step["usageDetails"].get("output_reasoning_tokens", 0),
        }
    if step["type"] == "TOOL":
        return about | {"kind": "tool", "input": step["input"] or "", "output": step["output"] or ""}
    return about | {"kind": "other"}


def _seconds(step: Json) -> float | None:
    return round((_time(step, "endTime") - _time(step)).total_seconds(), 1) if step["endTime"] else None


def _parsed(text: Any) -> Json:
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}

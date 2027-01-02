"""What the twin learns from Ahmed's Telegram replies, and the questions that still wait for one.

Kept in PostgreSQL, like the conversations. Without a database (local development and the evals) it is files in the
repo's knowledge/ folder:
  pending/<telegram_message_id>.json   questions waiting for a reply
  qa/<timestamp>-<uuid>.json           answered questions
Every answer is saved on its own, so none is ever overwritten. If a question was answered more than once, the newest
answer counts.
"""

import json
import re
import time
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import psycopg

import database
from config import get_settings
from database import LearnedAnswer

# How long the Q&A list is reused before reading it again from storage
CACHE_SECONDS = 60

_qa_cache: list[LearnedAnswer] | None = None
_qa_cache_time = 0.0


def _save_file(path: Path, data: Mapping[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_files(folder: str) -> list[dict[str, Any]]:
    """Everything saved in this folder, sorted by file name"""
    files = sorted((get_settings().knowledge_dir / folder).glob("*.json"))
    return [json.loads(file.read_text(encoding="utf-8")) for file in files]


def _pending_file(telegram_message_id: int) -> Path:
    return get_settings().knowledge_dir / "pending" / f"{telegram_message_id}.json"


def _same_question(question: str) -> str:
    """The question without capitals, punctuation and extra spaces: equal for two copies of one question"""
    return " ".join(re.findall(r"\w+", question.lower()))


def is_pending(question: str) -> bool:
    """Was this question already sent to Ahmed, and is it still waiting for a reply?"""
    if get_settings().uses_database:
        waiting = database.open_questions()
    else:
        waiting = [pending["question"] for pending in _read_files("pending")]
    return _same_question(question) in map(_same_question, waiting)


def save_pending(telegram_message_id: int, question: str) -> None:
    """Remember which question a Telegram notification was about, so a reply to it can be matched exactly"""
    if get_settings().uses_database:
        database.add_open_question(telegram_message_id, question)
    else:
        _save_file(
            _pending_file(telegram_message_id), {"question": question, "asked_at": datetime.now(UTC).isoformat()}
        )


def save_reply(telegram_message_id: int, answer: str) -> str | None:
    """Learn Ahmed's answer to the question in this Telegram message. Returns the question, or None if unknown"""
    global _qa_cache
    if get_settings().uses_database:
        question = database.answer_question(telegram_message_id, answer)
    else:
        question = _answer_in_files(telegram_message_id, answer)
    _qa_cache = None  # make the new answer visible immediately in this container
    return question


def _answer_in_files(telegram_message_id: int, answer: str) -> str | None:
    pending = _pending_file(telegram_message_id)
    if not pending.exists():
        return None
    question = cast(str, json.loads(pending.read_text(encoding="utf-8"))["question"])
    now = datetime.now(UTC)
    _save_file(
        get_settings().knowledge_dir / "qa" / f"{now.strftime('%Y%m%dT%H%M%S%f')}-{uuid.uuid4().hex[:8]}.json",
        {"question": question, "answer": answer, "answered_at": now.isoformat()},
    )
    pending.unlink()
    return question


def list_qa() -> list[LearnedAnswer]:
    """All answered questions, oldest first, one answer per question (cached for CACHE_SECONDS)"""
    global _qa_cache, _qa_cache_time
    if _qa_cache is not None and time.monotonic() - _qa_cache_time < CACHE_SECONDS:
        return _qa_cache

    try:
        if get_settings().uses_database:
            entries = database.learned_answers()
        else:
            entries = cast(list[LearnedAnswer], _read_files("qa"))
    except psycopg.OperationalError as e:
        # Answer without what was learned rather than failing the whole chat
        database.report_problem("Learned answers not loaded", e)
        return _qa_cache or []

    # Oldest first, so a newer answer to the same question replaces the older one
    _qa_cache = list({_same_question(entry["question"]): entry for entry in entries}.values())
    _qa_cache_time = time.monotonic()
    return _qa_cache

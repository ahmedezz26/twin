"""Tells Ahmed on Telegram when the live twin has a problem: otherwise only the visitor would notice.

At most one message an hour for each kind of problem. It says what kind of error it was, and never contains anything
from a chat or the full text of an error. Those details are only in the log.

When the whole twin is down, it can't send anything either: this is no replacement for a check from outside.
"""

import time
from datetime import timedelta
from typing import Literal

import psycopg
from fastapi import HTTPException
from openai import APIConnectionError, APIStatusError, APITimeoutError

import database
import tools
from config import get_settings

PAUSE = timedelta(hours=1)

Problem = Literal["no answer", "database"]

# What OpenRouter's most likely errors mean
HINTS = {401: "the key isn't accepted", 402: "usually: no credit left", 429: "too many requests"}

# When this container sent its last message about each problem
_last_sent: dict[Problem, float] = {}


def no_answer(error: Exception) -> None:
    """A visitor got an error instead of an answer"""
    _send("no answer", f"⚠️ Your twin couldn't answer a visitor.\n\nReason: {_reason(error)}.")


def database_down() -> None:
    """Visitors still get answers, so nobody would notice"""
    _send(
        "database",
        "⚠️ Your twin can't reach its database.\n\nVisitors still get answers, but their chats aren't saved.",
    )


def _reason(error: Exception) -> str:
    """Only the kind of error: the full text could quote the visitor"""
    cause = error.__cause__ or error  # an HTTPException has the text for the visitor, and its cause the real error
    match cause:
        case APIStatusError(status_code=code):
            hint = HINTS.get(code)
            return f"OpenRouter answered with error {code}" + (f" ({hint})" if hint else "")
        case APITimeoutError():
            return "OpenRouter took too long"
        case APIConnectionError():
            return "OpenRouter can't be reached"
        case HTTPException(detail=detail):
            return str(detail)  # one of our own sentences
        case _:
            return type(cause).__name__


def _send(problem: Problem, text: str) -> None:
    lambda_name = get_settings().aws_lambda_function_name
    if not lambda_name:
        return  # on a laptop, whoever works there sees the error
    try:
        if _is_due(problem):
            text += (
                f"\n\nDetails are in the log /aws/lambda/{lambda_name}. You get at most one message an hour about this."
            )
            tools.send_telegram(text)
    except Exception as e:  # noqa: BLE001 - a broken alert must never cost the visitor the answer
        print(f"Alert not sent: {type(e).__name__}")


def _is_due(problem: Problem) -> bool:
    """Was there no message about this problem in the last hour? Then the caller has to send one now"""
    now = time.monotonic()
    if problem in _last_sent and now - _last_sent[problem] < PAUSE.total_seconds():
        return False
    _last_sent[problem] = now
    if problem == "database":
        return True  # it can't be asked now
    try:
        # Other containers may have sent one
        return database.claim_alert(problem, PAUSE)
    except psycopg.OperationalError as e:
        database.report_problem("Last alert not checked", e)
        return True

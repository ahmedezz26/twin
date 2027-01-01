"""A visitor's thumb up or down on an answer. Langfuse keeps it as a score on the trace of that answer.

Only a recorded answer can be rated, so only one in a chat whose visitor agreed to it (see tracing.py).

The page gets a ticket with every such answer and sends it back with the thumb. We signed it, so nobody can rate an
answer that isn't theirs, or one that never existed. That is also why the thumbs don't go to Langfuse directly: the
key for it would be in a public page, for everyone to use.

A thumb tells us which chats to read. It is not a measure of quality: few visitors press one, and mostly when they
are very happy or very unhappy.
"""

from datetime import UTC, datetime, timedelta

import jwt

import langfuse_api
from config import get_settings
from ssm_secrets import get_secret

NAME = "visitor_thumb"  # what was pressed, not "quality", which it isn't
TICKET_LIFETIME = timedelta(days=1)  # for a page that stays open


class BadTicketError(Exception):
    pass


def _key() -> str:
    """Any secret that only the backend knows is good enough to sign with"""
    return get_secret("langfuse_secret_key") or ""


def ticket(trace_id: str) -> str:
    """Allows whoever has it to rate this one answer"""
    now = datetime.now(UTC)
    return jwt.encode({"trace": trace_id, "iat": now, "exp": now + TICKET_LIFETIME}, _key(), "HS256")


def save(ticket: str, up: bool) -> None:
    """Save the thumb, or replace the one that this answer already has"""
    if not langfuse_api.has_keys():
        raise BadTicketError("there is nothing to rate without Langfuse")
    try:
        # Our choice of algorithm, never the ticket's: it could ask for "none"
        claims = jwt.decode(ticket, _key(), algorithms=["HS256"], options={"require": ["trace", "iat", "exp"]})
    except jwt.PyJWTError as e:
        raise BadTicketError(type(e).__name__) from e

    score = {
        # Langfuse replaces a score that has the same id and the same time
        "id": f"thumb-{claims['trace']}",
        "timestamp": datetime.fromtimestamp(claims["iat"], UTC).isoformat(),
        "traceId": claims["trace"],
        "name": NAME,
        "value": int(up),
        "dataType": "BOOLEAN",
        "environment": get_settings().langfuse_environment,
    }
    langfuse_api.call("POST", "scores", [score])

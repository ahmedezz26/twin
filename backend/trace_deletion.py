"""Deletes traces in Langfuse: the old ones, and those of a chat that its visitor deletes.

Langfuse's free plan never deletes anything by itself. So a GitHub job runs this file once a day
(.github/workflows/delete-old-traces.yml). Like tracing.py, it does nothing without the two LANGFUSE_*_KEY settings.

Only numbers are printed, never an id or a text: the logs of a public repository can be read by anyone.
"""

import base64
import json
import urllib.request
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from config import get_settings

MAX_AGE_DAYS = 25
# On the free plan, the API finds nothing older than this. MAX_AGE_DAYS is lower, to leave 5 days
# for noticing that the daily job has stopped
FINDABLE_DAYS = 30

STEPS_PER_PAGE = 1000  # the most that Langfuse allows
TRACES_PER_REQUEST = 1000  # the same, for deleting
TIMEOUT_SECONDS = 3


def _has_keys() -> bool:
    return bool(get_settings().langfuse_public_key)  # config.py makes sure that there is one key only with the other


def _call(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    settings = get_settings()
    secret_key = settings.langfuse_secret_key.get_secret_value() if settings.langfuse_secret_key else ""
    keys = base64.b64encode(f"{settings.langfuse_public_key}:{secret_key}".encode()).decode()
    request = urllib.request.Request(  # noqa: S310 - the address comes from our own settings
        f"{settings.langfuse_base_url.rstrip('/')}/api/public/{path}",
        method=method,
        data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Basic {keys}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - see above
        answer: dict[str, Any] = json.loads(response.read())
        return answer


def _delete(until: datetime, **search: str) -> int:
    """Delete every trace that started before `until` and fits the search; returns how many"""
    search["fromStartTime"] = (datetime.now(UTC) - timedelta(days=FINDABLE_DAYS)).isoformat()
    search["toStartTime"] = until.isoformat()
    search["fields"] = "core"  # without the texts
    search["limit"] = str(STEPS_PER_PAGE)

    # Langfuse lists the steps, and a trace has several: a dict keeps each trace once, in order
    traces: dict[str, None] = {}
    while True:
        page = _call("GET", f"v2/observations?{urlencode(search)}")
        traces.update(dict.fromkeys(step["traceId"] for step in page["data"]))
        if not (cursor := page["meta"].get("cursor")):  # a page can be empty although more follow
            break
        search["cursor"] = cursor

    ids = list(traces)
    for start in range(0, len(ids), TRACES_PER_REQUEST):
        _call("DELETE", "traces", {"traceIds": ids[start : start + TRACES_PER_REQUEST]})
    return len(ids)


def delete_older_than(days: int) -> int:
    """Delete all traces older than this; returns how many. Langfuse needs up to about 15 minutes to do it"""
    return _delete(until=datetime.now(UTC) - timedelta(days=days))


def delete_chat(session_id: str) -> None:
    """Delete the traces of one chat. Never fails: what stays is deleted by the daily job"""
    if not _has_keys():
        return
    try:
        _delete(until=datetime.now(UTC), sessionId=session_id)
    except Exception as e:  # noqa: BLE001 - whatever goes wrong here, the visitor's chat itself is deleted
        reason = f"{type(e).__name__} {getattr(e, 'code', '')}".strip()  # e.g. 403: the key may not delete
        print(f"Traces of a deleted chat not deleted: {reason}")


def main() -> None:
    if not _has_keys():
        print("Nothing deleted: there are no Langfuse keys.")
        return
    print(f"Deleted {delete_older_than(MAX_AGE_DAYS)} traces older than {MAX_AGE_DAYS} days.")


if __name__ == "__main__":
    main()

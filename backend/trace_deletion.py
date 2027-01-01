"""Deletes traces in Langfuse: the old ones, and those of a chat that its visitor deletes.

Langfuse's free plan never deletes anything by itself. So a GitHub job runs this file once a day
(.github/workflows/delete-old-traces.yml). Like tracing.py, it does nothing without the two LANGFUSE_*_KEY settings.

Only numbers are printed, never an id or a text: the logs of a public repository can be read by anyone.
"""

from datetime import UTC, datetime, timedelta

import langfuse_api
import thumbs

MAX_AGE_DAYS = 25
# On the free plan, the API finds nothing older than this. MAX_AGE_DAYS is lower, to leave 5 days
# for noticing that the daily job has stopped
FINDABLE_DAYS = 30

STEPS_PER_PAGE = 1000  # the most that Langfuse allows
TRACES_PER_REQUEST = 1000  # the same, for deleting
THUMBS_PER_REQUEST = 100  # the same, for finding scores


def _delete(until: datetime, **search: str) -> list[str]:
    """Delete every trace that started before `until` and fits the search; returns their ids"""
    search["fromStartTime"] = (datetime.now(UTC) - timedelta(days=FINDABLE_DAYS)).isoformat()
    search["toStartTime"] = until.isoformat()
    search["fields"] = "core"  # without the texts
    search["limit"] = str(STEPS_PER_PAGE)

    # A dict keeps each trace once, in order
    ids = list(dict.fromkeys(step["traceId"] for step in langfuse_api.find_steps(search)))
    for start in range(0, len(ids), TRACES_PER_REQUEST):
        langfuse_api.call("DELETE", "traces", {"traceIds": ids[start : start + TRACES_PER_REQUEST]})
    return ids


def _delete_thumbs(**search: str) -> None:
    """Langfuse keeps the scores of a trace that is deleted, so they need their own request, one by one"""
    search |= {"name": thumbs.NAME, "limit": str(THUMBS_PER_REQUEST)}
    for score in list(langfuse_api.find_scores(search)):  # all of them first: deleting would move the pages
        langfuse_api.call("DELETE", f"scores/{score['id']}")


def delete_older_than(days: int) -> int:
    """Delete all traces older than this; returns how many. Langfuse needs up to about 15 minutes to do it"""
    until = datetime.now(UTC) - timedelta(days=days)
    traces = _delete(until)
    _delete_thumbs(toTimestamp=until.isoformat())  # by their own age, so none is ever left behind
    return len(traces)


def delete_chat(session_id: str) -> None:
    """Delete the traces of one chat. Never fails: what stays is deleted by the daily job"""
    if not langfuse_api.has_keys():
        return
    try:
        traces = _delete(until=datetime.now(UTC), sessionId=session_id)
        for start in range(0, len(traces), THUMBS_PER_REQUEST):
            _delete_thumbs(traceId=",".join(traces[start : start + THUMBS_PER_REQUEST]))
    except Exception as e:  # noqa: BLE001 - whatever goes wrong here, the visitor's chat itself is deleted
        reason = f"{type(e).__name__} {getattr(e, 'code', '')}".strip()  # e.g. 403: the key may not delete
        print(f"Traces of a deleted chat not deleted: {reason}")


def main() -> None:
    if not langfuse_api.has_keys():
        print("Nothing deleted: there are no Langfuse keys.")
        return
    print(f"Deleted {delete_older_than(MAX_AGE_DAYS)} traces older than {MAX_AGE_DAYS} days.")


if __name__ == "__main__":
    main()

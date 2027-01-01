"""The few requests to Langfuse that we make ourselves: finding steps and deleting traces.

Sending the traces is the work of Langfuse's own library, see tracing.py.
"""

import base64
import json
import urllib.request
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlencode

from config import get_settings
from ssm_secrets import get_secret

Json = dict[str, Any]


def has_keys() -> bool:
    return bool(get_settings().langfuse_public_key)  # config.py makes sure that there is one key only with the other


def call(method: str, path: str, body: Json | None = None, timeout: float = 3) -> Json:
    settings = get_settings()
    keys = base64.b64encode(f"{settings.langfuse_public_key}:{get_secret('langfuse_secret_key')}".encode()).decode()
    request = urllib.request.Request(  # noqa: S310 - the address comes from our own settings
        f"{settings.langfuse_base_url.rstrip('/')}/api/public/{path}",
        method=method,
        data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Basic {keys}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - see above
        answer: Json = json.loads(response.read())
        return answer


def find_steps(search: dict[str, str], timeout: float = 3) -> Iterator[Json]:
    """Every step that fits the search, newest first. A trace has several steps"""
    search = dict(search)
    while True:
        page = call("GET", f"v2/observations?{urlencode(search)}", timeout=timeout)
        yield from page["data"]
        if not (cursor := page["meta"].get("cursor")):  # a page can be empty although more follow
            return
        search["cursor"] = cursor

"""Who is asking? The only place that decides it; every endpoint with private data goes through here.

For now it can only be the pretend user of a laptop (PRETEND_USER, refused on Lambda, see config.py).
A real sign-in will replace it here, without touching the endpoints.
"""

from typing import Annotated

from fastapi import Depends, HTTPException

from config import get_settings


def current_user() -> str | None:
    """The id of the signed-in user, or None for a visitor (chatting is open to everyone)"""
    return get_settings().pretend_user or None


CurrentUser = Annotated[str | None, Depends(current_user)]


def require_user(user_id: CurrentUser) -> str:
    """Like current_user, for endpoints that make no sense without one"""
    if user_id is None:
        raise HTTPException(status_code=401, detail="Please sign in")
    return user_id


SignedInUser = Annotated[str, Depends(require_user)]

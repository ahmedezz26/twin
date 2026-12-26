"""Who is asking? The only place that decides it; every endpoint with private data goes through here.

Signing in, once: the page sends the token (a JWT) it got from the sign-in provider, Google. Anyone can read or write
such a token, so it only counts when its signature was made with the provider's private key. We check that with the
provider's public keys (AUTH_JWKS_URL). Then we start our own session, because Google's token lasts only an hour.

After that: the page sends our session token with every request, "Authorization: Bearer <token>". It is a long random
text without any meaning. The database knows its hash, whose it is and when it ends.
"""

import hashlib
import logging
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from enum import Enum
from functools import lru_cache
from typing import Annotated, Literal

import jwt
import psycopg
from fastapi import Depends, Header, HTTPException

import database
from config import get_settings

logger = logging.getLogger(__name__)

# How far the provider's clock and ours may differ, in seconds
CLOCK_DIFFERENCE = 10
# Shorter is safer (a stolen token works until then), longer is more comfortable
SESSION_LIFETIME = timedelta(days=7)


class Unknown(Enum):
    USER = "someone who is signed in, but the database is down and can't say who"


def _sign_in_again() -> HTTPException:
    return HTTPException(status_code=401, detail="Please sign in again", headers={"WWW-Authenticate": "Bearer"})


def _not_available() -> HTTPException:
    """Our fault, so not a 401: signing in again wouldn't help"""
    return HTTPException(status_code=503, detail="Sign-in is not available right now")


@contextmanager
def _needs_database(what: str) -> Iterator[None]:
    try:
        yield
    except psycopg.OperationalError as e:
        database.report_problem(what, e)
        raise _not_available() from e


# --- Signing in: the provider's token -----------------------------------------------------


@lru_cache(maxsize=1)
def _key_client(url: str) -> jwt.PyJWKClient:
    """Downloads the provider's public keys and remembers them for a few minutes"""
    return jwt.PyJWKClient(url, timeout=5)


def _verified_user(id_token: str) -> str:
    """The user id inside the provider's token, once everything about it is checked. Raises jwt.PyJWTError otherwise."""
    settings = get_settings()
    if not settings.auth_jwks_url:
        raise jwt.InvalidTokenError("sign-in isn't configured")

    claims = jwt.decode(
        id_token,
        _key_client(settings.auth_jwks_url).get_signing_key_from_jwt(id_token),
        algorithms=["RS256"],  # our choice, never the token's: it could ask for "none"
        issuer=settings.auth_issuer,
        audience=settings.auth_audience,
        leeway=CLOCK_DIFFERENCE,
        options={"require": ["exp", "iss", "aud", "sub"]},  # a missing claim would otherwise go unchecked
    )
    user_id: str = claims["sub"]
    if not user_id:
        raise jwt.InvalidTokenError("the user id is empty")
    return user_id


def start_session(id_token: str) -> tuple[str, datetime]:
    """Exchange the provider's token for a session of our own: its token, and when it ends"""
    try:
        user_id = _verified_user(id_token)
    except jwt.PyJWKClientConnectionError as e:
        logger.error("Can't download the sign-in provider's public keys: %r", e)
        raise _not_available() from e
    except jwt.PyJWTError as e:
        # For us, not for the caller; %r keeps a forged token from faking log lines
        logger.warning("Refused a token: %r", e)
        raise _sign_in_again() from e

    token = secrets.token_urlsafe(32)  # 256 random bits: nobody can guess it
    with _needs_database("Session not started"):
        return token, database.create_session(_hash(token), user_id, SESSION_LIFETIME)


# --- After that: our own session token ----------------------------------------------------


def _hash(token: str) -> bytes:
    """What the database stores instead of the token: easy to compute from the token, impossible to turn back.

    A fast hash is fine here. Passwords need a slow one, because people choose passwords that can be guessed.
    """
    return hashlib.sha256(token.encode()).digest()


def _bearer_token(authorization: str) -> str:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not get_settings().auth_jwks_url:  # no sign-in, so no sessions either
        raise _sign_in_again()
    return token


def current_user(authorization: Annotated[str | None, Header()] = None) -> str | Literal[Unknown.USER] | None:
    """The id of the signed-in user, or None for a visitor (chatting is open to everyone).

    A bad token is an error, not a visitor: a chat would otherwise lose its owner when a session ends.
    """
    if authorization is None:
        return None

    token = _bearer_token(authorization)
    try:
        user_id = database.session_user(_hash(token))
    except psycopg.OperationalError as e:
        database.report_problem("Session not checked", e)
        return Unknown.USER
    if user_id is None:
        raise _sign_in_again()
    return user_id


CurrentUser = Annotated[str | Literal[Unknown.USER] | None, Depends(current_user)]


def require_user(user_id: CurrentUser) -> str:
    """Like current_user, for endpoints that make no sense without one"""
    if user_id is None:
        raise HTTPException(status_code=401, detail="Please sign in")
    if user_id is Unknown.USER:
        raise _not_available()
    return user_id


SignedInUser = Annotated[str, Depends(require_user)]


def end_session(authorization: Annotated[str, Header()]) -> None:
    """Sign out: from now on nobody can use this token, not even someone who copied it"""
    with _needs_database("Session not ended"):
        database.delete_session(_hash(_bearer_token(authorization)))

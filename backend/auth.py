"""Who is asking? The only place that decides it; every endpoint with private data goes through here.

A signed-in user sends a token (a JWT) with every request: "Authorization: Bearer <token>". Anyone can read or
write such a token, so it only counts when its signature was made with the sign-in provider's private key.
We check that with the provider's public keys (AUTH_JWKS_URL), without asking the provider about each request.

On a laptop, a request without a token can act as the pretend user (PRETEND_USER, refused on Lambda, see config.py).
"""

import logging
from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import Depends, Header, HTTPException

from config import get_settings

logger = logging.getLogger(__name__)

# How far the provider's clock and ours may differ, in seconds
CLOCK_DIFFERENCE = 10


@lru_cache(maxsize=1)
def _key_client(url: str) -> jwt.PyJWKClient:
    """Downloads the provider's public keys and remembers them for a few minutes"""
    return jwt.PyJWKClient(url, timeout=5)


def _verified_user(token: str) -> str:
    """The user id inside a token, once everything about the token is checked. Raises jwt.PyJWTError otherwise."""
    settings = get_settings()
    if not settings.auth_jwks_url:
        raise jwt.InvalidTokenError("sign-in isn't configured")

    claims = jwt.decode(
        token,
        _key_client(settings.auth_jwks_url).get_signing_key_from_jwt(token),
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


def current_user(authorization: Annotated[str | None, Header()] = None) -> str | None:
    """The id of the signed-in user, or None for a visitor (chatting is open to everyone).

    A bad token is an error, not a visitor: a chat would otherwise lose its owner when a sign-in expires.
    """
    if authorization is None:
        return get_settings().pretend_user or None

    scheme, _, token = authorization.partition(" ")
    try:
        if scheme.lower() != "bearer":
            raise jwt.InvalidTokenError("not a bearer token")
        return _verified_user(token)
    except jwt.PyJWKClientConnectionError as e:
        logger.error("Can't download the sign-in provider's public keys: %r", e)
        raise HTTPException(status_code=503, detail="Sign-in is not available right now") from e
    except jwt.PyJWTError as e:
        logger.warning(
            "Refused a token: %r", e
        )  # for us, not for the caller; %r keeps a forged token from faking log lines
        raise HTTPException(
            status_code=401, detail="Please sign in again", headers={"WWW-Authenticate": "Bearer"}
        ) from e


CurrentUser = Annotated[str | None, Depends(current_user)]


def require_user(user_id: CurrentUser) -> str:
    """Like current_user, for endpoints that make no sense without one"""
    if user_id is None:
        raise HTTPException(status_code=401, detail="Please sign in")
    return user_id


SignedInUser = Annotated[str, Depends(require_user)]

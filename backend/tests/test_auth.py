"""Tests for signing in: which of the provider's tokens we accept, and above all which ones we refuse.

A pretend identity provider signs the tokens with its own private key, exactly as a real one does.
What happens after that, with our own sessions, is in test_sessions.py.
"""

import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

import auth
import config
import database
from tests.test_conversations import save

ISSUER = "https://sign-in.example"
AUDIENCE = "twin-website"

PROVIDER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ATTACKER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_token(key=PROVIDER_KEY, algorithm="RS256", key_id="key-1", **changes):
    """A valid token for Anna, unless the test changes something. A claim set to None is left out."""
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": "anna", "iat": now, "exp": now + 60, **changes}
    claims = {name: value for name, value in claims.items() if value is not None}
    return jwt.encode(claims, key, algorithm=algorithm, headers={"kid": key_id})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def ask_for_session(client, id_token):
    return client.post("/session", json={"id_token": id_token})


def sign_in(client, user="anna"):
    """Signs in and returns the headers the page sends from then on"""
    response = ask_for_session(client, make_token(sub=user))
    assert response.status_code == 201
    return bearer(response.json()["token"])


@pytest.fixture
def provider(chats, settings, monkeypatch):
    """Sign-in switched on. Returns the list of downloads of the provider's public keys."""
    signed_in_settings = settings.model_copy(
        update={"auth_issuer": ISSUER, "auth_audience": AUDIENCE, "auth_jwks_url": f"{ISSUER}/jwks.json"}
    )
    monkeypatch.setattr(config, "_settings", signed_in_settings)
    auth._key_client.cache_clear()

    downloads = []
    public_key = jwt.algorithms.RSAAlgorithm.to_jwk(PROVIDER_KEY.public_key(), as_dict=True)

    def download(self):
        downloads.append(self.uri)
        return {"keys": [{**public_key, "kid": "key-1", "use": "sig", "alg": "RS256"}]}

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", download)
    return downloads


# --- Accepted --------------------------------------------------------------------------


def test_after_signing_in_i_see_my_own_chats(client, provider):
    save("anna", "Anna's question")
    save("ben", "Ben's question")

    response = client.get("/conversations", headers=sign_in(client))

    assert response.status_code == 200
    assert [c["title"] for c in response.json()] == ["Anna's question"]


def test_the_public_keys_are_downloaded_only_once(client, provider):
    for _ in range(3):
        sign_in(client)

    assert provider == [f"{ISSUER}/jwks.json"]


# --- Refused ---------------------------------------------------------------------------


def changed_after_signing():
    """Anna's real token, with Ben's id written into it. The signature is still the one for Anna."""
    header, _, signature = make_token().split(".")
    _, bens_claims, _ = make_token(sub="ben").split(".")
    return f"{header}.{bens_claims}.{signature}"


def signed_with_the_public_key():
    """The classic trick: use the public key, which everyone knows, as an HS256 password."""
    public_pem = PROVIDER_KEY.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    header, claims, _ = make_token(key="x" * 32, algorithm="HS256").split(".")
    signature = jwt.algorithms.HMACAlgorithm(jwt.algorithms.HMACAlgorithm.SHA256).sign(
        f"{header}.{claims}".encode(), public_pem
    )
    return f"{header}.{claims}.{jwt.utils.base64url_encode(signature).decode()}"


BAD_TOKENS = {
    "changed after signing": changed_after_signing,
    "signed by someone else": lambda: make_token(key=ATTACKER_KEY),
    "signed with the public key": signed_with_the_public_key,
    "not signed at all": lambda: make_token(key=None, algorithm="none"),
    "unknown key": lambda: make_token(key_id="key-2"),
    "expired": lambda: make_token(exp=int(time.time()) - 60),
    "never expires": lambda: make_token(exp=None),
    "from another provider": lambda: make_token(iss="https://evil.example"),
    "made for another app": lambda: make_token(aud="another-website"),
    "without an audience": lambda: make_token(aud=None),
    "without a user": lambda: make_token(sub=None),
    "with an empty user": lambda: make_token(sub=""),
    "not a token": lambda: "hello",
    "empty": lambda: "",
}


@pytest.mark.parametrize("bad_token", BAD_TOKENS.values(), ids=BAD_TOKENS.keys())
def test_a_bad_token_gives_no_session(client, provider, chats, bad_token):
    response = ask_for_session(client, bad_token())

    assert response.status_code == 401
    assert response.json() == {"detail": "Please sign in again"}
    assert response.headers["www-authenticate"] == "Bearer"
    assert chats.execute("SELECT count(*) FROM sessions").fetchone() == (0,)


def test_the_providers_token_only_counts_for_signing_in(client, provider):
    assert client.get("/conversations", headers=bearer(make_token())).status_code == 401


def test_nobody_gets_a_session_when_sign_in_is_not_switched_on(client, chats):
    response = ask_for_session(client, make_token())

    assert response.status_code == 401
    assert response.json() == {"detail": "Please sign in again"}


def test_no_session_is_looked_up_when_sign_in_is_not_switched_on(client, chats, monkeypatch):
    # Like on the live site, where the table for sessions may not even exist
    monkeypatch.setattr(database, "session_user", lambda token_hash: pytest.fail("looked for a session"))

    assert client.get("/conversations", headers=bearer("x" * 43)).status_code == 401


# --- Without a token, and when the provider is down ----------------------------------------------


def test_without_a_token_there_is_no_history(client, provider):
    assert client.get("/conversations").status_code == 401
    assert provider == []


def test_when_the_keys_cannot_be_downloaded_it_is_our_fault_not_the_users(client, provider, monkeypatch):
    def broken(self):
        raise jwt.PyJWKClientConnectionError("no connection")

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", broken)

    assert ask_for_session(client, make_token()).status_code == 503  # not 401: signing in again wouldn't help

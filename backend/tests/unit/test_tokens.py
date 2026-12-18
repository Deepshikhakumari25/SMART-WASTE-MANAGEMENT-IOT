"""Unit tests for HS256 access tokens and refresh-token helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import pytest

from app.security.tokens import (
    TokenError,
    create_access_token,
    decode_access_token,
    hash_refresh_token,
    new_refresh_token,
)

SECRET = "unit-test-secret"
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def make_token(*, subject=1, username="alice", role="VIEWER", now=NOW, delta=timedelta(minutes=15), secret=SECRET):
    return create_access_token(
        subject=subject,
        username=username,
        role=role,
        secret=secret,
        now=now,
        expires_delta=delta,
    )


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def forge(header: dict, payload: dict, secret: str | None = SECRET) -> str:
    """Build a token with arbitrary header/payload to test decoder hardening."""
    header_segment = _b64(json.dumps(header).encode())
    payload_segment = _b64(json.dumps(payload).encode())
    signing_input = f"{header_segment}.{payload_segment}"
    if secret is None:
        signature = b""
    else:
        signature = hmac.new(secret.encode(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_b64(signature)}"


class TestAccessTokens:
    def test_round_trip_claims(self):
        token = make_token()
        payload = decode_access_token(token, secret=SECRET, now=NOW + timedelta(minutes=1))
        assert payload["sub"] == "1"
        assert payload["username"] == "alice"
        assert payload["role"] == "VIEWER"
        assert payload["type"] == "access"
        assert payload["jti"]
        assert payload["exp"] == int((NOW + timedelta(minutes=15)).timestamp())

    def test_tampered_payload_is_rejected(self):
        token = make_token()
        header, _, signature = token.split(".")
        forged_payload = _b64(json.dumps({"sub": "1", "type": "access", "exp": 9999999999}).encode())
        with pytest.raises(TokenError):
            decode_access_token(f"{header}.{forged_payload}.{signature}", secret=SECRET, now=NOW)

    def test_wrong_secret_is_rejected(self):
        with pytest.raises(TokenError):
            decode_access_token(make_token(), secret="other-secret", now=NOW)

    def test_expired_token_is_rejected(self):
        token = make_token(delta=timedelta(minutes=-1))
        with pytest.raises(TokenError):
            decode_access_token(token, secret=SECRET, now=NOW)

    def test_expiry_boundary_is_enforced(self):
        token = make_token(delta=timedelta(minutes=1))
        assert decode_access_token(token, secret=SECRET, now=NOW + timedelta(seconds=59))
        with pytest.raises(TokenError):
            decode_access_token(token, secret=SECRET, now=NOW + timedelta(minutes=1))

    def test_alg_none_is_rejected(self):
        payload = {"sub": "1", "type": "access", "exp": int((NOW + timedelta(minutes=5)).timestamp())}
        token = forge({"alg": "none", "typ": "JWT"}, payload, secret=None)
        with pytest.raises(TokenError):
            decode_access_token(token, secret=SECRET, now=NOW)

    def test_algorithm_substitution_is_rejected(self):
        payload = {"sub": "1", "type": "access", "exp": int((NOW + timedelta(minutes=5)).timestamp())}
        token = forge({"alg": "HS512", "typ": "JWT"}, payload)
        with pytest.raises(TokenError):
            decode_access_token(token, secret=SECRET, now=NOW)

    def test_wrong_token_type_is_rejected(self):
        payload = {"sub": "1", "type": "refresh", "exp": int((NOW + timedelta(minutes=5)).timestamp())}
        token = forge({"alg": "HS256", "typ": "JWT"}, payload)
        with pytest.raises(TokenError):
            decode_access_token(token, secret=SECRET, now=NOW)

    @pytest.mark.parametrize("token", ["", "abc", "a.b", "a.b.c.d", "..", "not.a.token"])
    def test_malformed_tokens_are_rejected(self, token):
        with pytest.raises(TokenError):
            decode_access_token(token, secret=SECRET, now=NOW)

    def test_missing_expiry_is_rejected(self):
        token = forge({"alg": "HS256", "typ": "JWT"}, {"sub": "1", "type": "access"})
        with pytest.raises(TokenError):
            decode_access_token(token, secret=SECRET, now=NOW)

    def test_invalid_subject_is_rejected(self):
        payload = {"sub": "not-a-number", "type": "access", "exp": int((NOW + timedelta(minutes=5)).timestamp())}
        token = forge({"alg": "HS256", "typ": "JWT"}, payload)
        with pytest.raises(TokenError):
            decode_access_token(token, secret=SECRET, now=NOW)

    def test_empty_secret_is_rejected(self):
        with pytest.raises(ValueError):
            make_token(secret="")


class TestRefreshTokens:
    def test_tokens_are_unique_and_hashes_stable(self):
        first = new_refresh_token()
        second = new_refresh_token()
        assert first != second
        assert len(first) >= 60
        assert hash_refresh_token(first) == hash_refresh_token(first)
        assert hash_refresh_token(first) != hash_refresh_token(second)
        assert len(hash_refresh_token(first)) == 64

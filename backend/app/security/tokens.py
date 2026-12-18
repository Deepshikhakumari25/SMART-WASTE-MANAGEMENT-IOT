"""JWT access tokens (HS256) and opaque refresh tokens, stdlib only.

Only HS256 is accepted when decoding; the header algorithm is never trusted
(``alg: none`` or algorithm substitution is rejected). Access tokens carry a
``type`` claim so another JWT cannot be replayed as an access token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import uuid
from datetime import datetime, timedelta

ACCESS_TOKEN_TYPE = "access"
_ALGORITHM = "HS256"


class TokenError(ValueError):
    """The token is malformed, tampered with or expired."""


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def create_access_token(
    *,
    subject: int,
    username: str,
    role: str,
    secret: str,
    now: datetime,
    expires_delta: timedelta,
) -> str:
    """Create a signed HS256 access token."""
    if not secret:
        raise ValueError("secret must not be empty")
    header = {"alg": _ALGORITHM, "typ": "JWT"}
    payload = {
        "sub": str(subject),
        "username": username,
        "role": role,
        "type": ACCESS_TOKEN_TYPE,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    header_segment = _encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode())
    payload_segment = _encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    signing_input = f"{header_segment}.{payload_segment}"
    signature = hmac.new(
        secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{signing_input}.{_encode(signature)}"


def decode_access_token(token: str, *, secret: str, now: datetime) -> dict:
    """Validate signature, algorithm, type and expiry; return the claims."""
    if not isinstance(token, str) or not secret:
        raise TokenError("malformed token")
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        raise TokenError("malformed token")
    try:
        header = json.loads(_decode(parts[0]))
        payload = json.loads(_decode(parts[1]))
        signature = _decode(parts[2])
    except Exception:
        raise TokenError("malformed token") from None
    if (
        not isinstance(header, dict)
        or header.get("alg") != _ALGORITHM
        or header.get("typ") != "JWT"
    ):
        raise TokenError("unsupported token")
    expected = hmac.new(
        secret.encode("utf-8"), f"{parts[0]}.{parts[1]}".encode("ascii"), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(signature, expected):
        raise TokenError("invalid signature")
    if not isinstance(payload, dict):
        raise TokenError("malformed payload")
    if payload.get("type") != ACCESS_TOKEN_TYPE:
        raise TokenError("invalid token type")
    expires_at = payload.get("exp")
    if isinstance(expires_at, bool) or not isinstance(expires_at, int):
        raise TokenError("missing expiry")
    if now.timestamp() >= expires_at:
        raise TokenError("token expired")
    subject = payload.get("sub")
    if not isinstance(subject, str) or not subject.isdigit():
        raise TokenError("invalid subject")
    return payload


def new_refresh_token() -> str:
    """Opaque high-entropy refresh token (returned to the client once)."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(raw: str) -> str:
    """Hash stored in the database; the raw token is never persisted."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

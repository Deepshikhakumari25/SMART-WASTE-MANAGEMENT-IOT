"""Security-related runtime values that must not be hardcoded.

When ``JWT_SECRET`` is not configured a random per-process secret is used:
authentication still works, but tokens do not survive a restart and are not
shared between workers. Deployments must set ``JWT_SECRET``.
"""

from __future__ import annotations

import secrets
from datetime import timedelta

from app.config import get_settings

_EPHEMERAL_JWT_SECRET = secrets.token_urlsafe(48)


def jwt_secret() -> str:
    return get_settings().jwt_secret or _EPHEMERAL_JWT_SECRET


def using_ephemeral_secret() -> bool:
    return not get_settings().jwt_secret


def access_token_ttl() -> timedelta:
    return timedelta(minutes=get_settings().access_token_expire_minutes)


def refresh_token_ttl() -> timedelta:
    return timedelta(days=get_settings().refresh_token_expire_days)

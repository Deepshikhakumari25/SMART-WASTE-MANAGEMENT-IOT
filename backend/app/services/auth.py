"""Authentication service: accounts, sessions and refresh-token rotation."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import RefreshToken, User
from app.schemas.auth import RegisterRequest, UserUpdate
from app.security.passwords import hash_password, verify_password
from app.security.settings import access_token_ttl, jwt_secret, refresh_token_ttl
from app.security.tokens import create_access_token, hash_refresh_token, new_refresh_token
from app.utils.classification import UserRole
from app.utils.time import utc_now


class AuthError(ValueError):
    """Invalid credentials or token (HTTP 401)."""


class AuthConflict(ValueError):
    """The request conflicts with account state (HTTP 409)."""


# Verified against when the username does not exist, so a failed login takes
# roughly the same time whether or not the account is known.
_DUMMY_HASH = hash_password("dummy-password-for-timing-only")


def _access_token(user: User, now: datetime) -> str:
    return create_access_token(
        subject=user.id,
        username=user.username,
        role=user.role,
        secret=jwt_secret(),
        now=now,
        expires_delta=access_token_ttl(),
    )


def register_user(session: Session, payload: RegisterRequest) -> User:
    """Create an account. The first account bootstraps as ADMIN, later ones VIEWER."""
    existing = session.scalar(select(User.id).where(User.username == payload.username))
    if existing is not None:
        raise AuthConflict("Username is already registered")
    user_count = int(session.scalar(select(func.count(User.id))) or 0)
    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
        role=(UserRole.ADMIN if user_count == 0 else UserRole.VIEWER).value,
        full_name=payload.full_name,
        is_active=True,
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise AuthConflict("Username is already registered") from None
    session.refresh(user)
    return user


def authenticate_user(session: Session, username: str, password: str) -> User:
    user = session.scalar(select(User).where(User.username == username.strip().lower()))
    stored = user.password_hash if user is not None else _DUMMY_HASH
    valid = verify_password(password, stored)
    if user is None or not valid or not user.is_active:
        raise AuthError("Invalid username or password")
    user.last_login_at = utc_now()
    session.commit()
    session.refresh(user)
    return user


def issue_token_pair(
    session: Session, user: User, *, now: datetime
) -> tuple[str, str, int]:
    """Return ``(access_token, refresh_token, expires_in_seconds)``."""
    access = _access_token(user, now)
    raw_refresh = new_refresh_token()
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh),
            family_id=uuid.uuid4().hex,
            expires_at=now + refresh_token_ttl(),
        )
    )
    session.commit()
    return access, raw_refresh, int(access_token_ttl().total_seconds())


def _revoke_family(session: Session, family_id: str, now: datetime) -> None:
    session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    session.commit()


def rotate_refresh_token(
    session: Session, raw_token: str, *, now: datetime
) -> tuple[User, str, str, int]:
    """Rotate a refresh token; reuse of a revoked token revokes its family."""
    token = session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
    )
    if token is None:
        raise AuthError("Invalid refresh token")
    if token.revoked_at is not None:
        # A rotated token was presented again: assume theft and kill the family.
        _revoke_family(session, token.family_id, now)
        raise AuthError("Refresh token has been revoked")
    if token.expires_at <= now:
        raise AuthError("Refresh token has expired")
    user = session.get(User, token.user_id)
    if user is None or not user.is_active:
        raise AuthError("Invalid refresh token")

    raw_replacement = new_refresh_token()
    replacement = RefreshToken(
        user_id=user.id,
        token_hash=hash_refresh_token(raw_replacement),
        family_id=token.family_id,
        expires_at=now + refresh_token_ttl(),
    )
    session.add(replacement)
    session.flush()
    token.revoked_at = now
    token.replaced_by_id = replacement.id
    access = _access_token(user, now)
    session.commit()
    return user, access, raw_replacement, int(access_token_ttl().total_seconds())


def revoke_refresh_token(session: Session, raw_token: str, *, now: datetime) -> None:
    """Logout: revoke the token's whole family. Unknown tokens are a no-op."""
    token = session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
    )
    if token is not None and token.revoked_at is None:
        _revoke_family(session, token.family_id, now)


def update_user(
    session: Session, actor: User, target: User, payload: UserUpdate
) -> User:
    data = payload.model_dump(exclude_unset=True, exclude_none=True)
    if not data:
        return target
    if target.id == actor.id and ("role" in data or "is_active" in data):
        raise AuthConflict("Administrators cannot change their own role or active status")
    loses_admin = target.role == UserRole.ADMIN.value and (
        data.get("role", UserRole.ADMIN) != UserRole.ADMIN or data.get("is_active") is False
    )
    if loses_admin:
        active_admins = int(
            session.scalar(
                select(func.count(User.id)).where(
                    User.role == UserRole.ADMIN.value, User.is_active.is_(True)
                )
            )
            or 0
        )
        if active_admins <= 1:
            raise AuthConflict("Cannot demote or deactivate the last active administrator")
    for field, value in data.items():
        setattr(target, field, value.value if isinstance(value, UserRole) else value)
    session.commit()
    session.refresh(target)
    return target

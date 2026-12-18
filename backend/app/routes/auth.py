"""Authentication, session and user-management endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.auth import (
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPairOut,
    UserOut,
    UserUpdate,
)
from app.security.dependencies import get_current_user, require_admin
from app.security.rate_limit import auth_rate_limit
from app.services import auth as auth_service
from app.utils.time import utc_now

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["authentication"])


def _client(request: Request) -> str | None:
    return request.client.host if request.client is not None else None


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limit)],
    summary="Register a user (first account becomes ADMIN, later accounts VIEWER)",
)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> UserOut:
    try:
        user = auth_service.register_user(db, payload)
    except auth_service.AuthConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    logger.info(
        "auth_user_registered",
        extra={"event": "auth_user_registered", "user_id": user.id, "role": user.role},
    )
    return UserOut.model_validate(user)


@router.post(
    "/login",
    response_model=TokenPairOut,
    dependencies=[Depends(auth_rate_limit)],
    summary="Log in and receive an access + refresh token pair",
)
def login(
    payload: LoginRequest, request: Request, db: Session = Depends(get_db)
) -> TokenPairOut:
    try:
        user = auth_service.authenticate_user(db, payload.username, payload.password)
    except auth_service.AuthError:
        logger.warning(
            "auth_login_failed",
            extra={
                "event": "auth_login_failed",
                "username": payload.username[:32],
                "client": _client(request),
            },
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    access, refresh, expires_in = auth_service.issue_token_pair(db, user, now=utc_now())
    logger.info(
        "auth_login_succeeded",
        extra={"event": "auth_login_succeeded", "user_id": user.id, "client": _client(request)},
    )
    return TokenPairOut(
        access_token=access,
        refresh_token=refresh,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@router.post(
    "/refresh",
    response_model=TokenPairOut,
    dependencies=[Depends(auth_rate_limit)],
    summary="Rotate a refresh token and issue a new token pair",
)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> TokenPairOut:
    try:
        user, access, refresh_token, expires_in = auth_service.rotate_refresh_token(
            db, payload.refresh_token, now=utc_now()
        )
    except auth_service.AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    logger.info("auth_token_refreshed", extra={"event": "auth_token_refreshed", "user_id": user.id})
    return TokenPairOut(
        access_token=access,
        refresh_token=refresh_token,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(auth_rate_limit)],
    summary="Revoke a refresh-token family (idempotent)",
)
def logout(payload: LogoutRequest, db: Session = Depends(get_db)) -> Response:
    auth_service.revoke_refresh_token(db, payload.refresh_token, now=utc_now())
    logger.info("auth_logout", extra={"event": "auth_logout"})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut, summary="Current user profile")
def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(user)


@router.get(
    "/users",
    response_model=list[UserOut],
    summary="List user accounts (ADMIN)",
)
def list_users(
    _: User = Depends(require_admin), db: Session = Depends(get_db)
) -> list[UserOut]:
    users = db.scalars(select(User).order_by(User.username)).all()
    return [UserOut.model_validate(user) for user in users]


@router.patch(
    "/users/{user_id}",
    response_model=UserOut,
    summary="Change a user's role, active status or name (ADMIN)",
)
def update_user(
    payload: UserUpdate,
    user_id: int = Path(gt=0, description="User identifier"),
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserOut:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"User {user_id} not found"
        )
    try:
        updated = auth_service.update_user(db, actor, target, payload)
    except auth_service.AuthConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    logger.info(
        "auth_user_updated",
        extra={
            "event": "auth_user_updated",
            "user_id": updated.id,
            "changed_fields": sorted(payload.model_dump(exclude_unset=True)),
        },
    )
    return UserOut.model_validate(updated)

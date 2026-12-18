"""API tests for registration, login, tokens, sessions and user management."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app.database import SessionLocal
from app.models import User
from app.security.rate_limit import reset_auth_limiter
from app.security.settings import jwt_secret
from app.security.tokens import create_access_token
from app.utils.time import utc_now


@pytest.fixture(autouse=True)
def _reset_limiter():
    reset_auth_limiter()
    yield
    reset_auth_limiter()


def register(client, username: str = "alice", password: str = "correct-horse-1", **extra):
    return client.post(
        "/api/auth/register", json={"username": username, "password": password, **extra}
    )


def login(client, username: str = "alice", password: str = "correct-horse-1"):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def access_token(client, username: str = "alice", password: str = "correct-horse-1") -> str:
    response = login(client, username, password)
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def delete_all_users() -> None:
    with SessionLocal() as session:
        session.execute(text("DELETE FROM refresh_tokens"))
        session.execute(text("DELETE FROM users"))
        session.commit()


class TestRegistration:
    def test_first_user_is_admin_and_later_users_are_viewers(self, client):
        delete_all_users()
        first = register(client, "alice")
        assert first.status_code == 201, first.text
        assert first.json()["role"] == "ADMIN"
        second = register(client, "bob")
        assert second.status_code == 201
        assert second.json()["role"] == "VIEWER"

    def test_duplicate_username_conflicts_case_insensitively(self, client):
        assert register(client, "alice").status_code == 201
        duplicate = register(client, "Alice")
        assert duplicate.status_code == 409
        assert "already registered" in duplicate.json()["detail"]

    def test_role_cannot_be_set_at_registration(self, client):
        response = register(client, "alice", role="ADMIN")
        assert response.status_code == 422

    def test_password_is_stored_hashed(self, client):
        assert register(client, "alice", "super-secret-1").status_code == 201
        with SessionLocal() as session:
            user = session.scalar(select(User).where(User.username == "alice"))
            assert user is not None
            assert user.password_hash != "super-secret-1"
            assert user.password_hash.startswith("scrypt$")
            assert "super-secret-1" not in user.password_hash

    @pytest.mark.parametrize(
        "payload",
        [
            {"username": "alice", "password": "short"},
            {"username": "ab", "password": "long-enough-1"},
            {"username": "bad name", "password": "long-enough-1"},
            {"username": "alice", "password": "        "},
            {"username": "alice", "password": "long-enough-1", "unexpected": True},
        ],
    )
    def test_invalid_registration_payloads(self, client, payload):
        assert client.post("/api/auth/register", json=payload).status_code == 422

    def test_username_is_normalised(self, client):
        created = register(client, "  Alice  ")
        assert created.status_code == 201
        assert created.json()["username"] == "alice"


class TestLogin:
    def test_login_returns_token_pair_and_profile(self, client):
        register(client, "alice")
        response = login(client, "alice")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["token_type"] == "bearer"
        assert body["expires_in"] > 0
        assert body["access_token"] and body["refresh_token"]
        assert body["refresh_token"] != body["access_token"]
        assert body["user"]["username"] == "alice"
        assert "password" not in str(body).lower()

    def test_wrong_password_and_unknown_user_share_a_generic_error(self, client):
        register(client, "alice")
        wrong = login(client, "alice", "wrong-password")
        unknown = login(client, "nobody", "whatever-1")
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json()["detail"] == unknown.json()["detail"] == "Invalid username or password"
        assert wrong.headers["www-authenticate"] == "Bearer"

    def test_inactive_user_cannot_login(self, client):
        created = register(client, "alice").json()
        assert client.patch(f"/api/auth/users/{created['id']}", json={"is_active": False}).status_code == 200
        assert login(client, "alice").status_code == 401

    def test_login_updates_last_login(self, client):
        register(client, "alice")
        login(client, "alice")
        with SessionLocal() as session:
            user = session.scalar(select(User).where(User.username == "alice"))
            assert user.last_login_at is not None

    def test_login_is_rate_limited(self, client):
        register(client, "alice")
        reset_auth_limiter()  # count only the login attempts
        statuses = [login(client, "alice", "wrong-password").status_code for _ in range(11)]
        assert statuses[:10] == [401] * 10
        assert statuses[10] == 429
        blocked = login(client, "alice", "wrong-password")
        assert blocked.headers["retry-after"]


class TestAccessTokens:
    def test_me_returns_the_profile(self, client):
        register(client, "alice")
        response = client.get("/api/auth/me", headers=auth(access_token(client)))
        assert response.status_code == 200
        assert response.json()["username"] == "alice"
        assert response.json()["role"] == "VIEWER"

    @pytest.mark.parametrize(
        "headers",
        [
            {"Authorization": ""},
            {"Authorization": "Bearer not-a-token"},
            {"Authorization": "Basic YWxpY2U6cGFzcw=="},
        ],
    )
    def test_missing_or_invalid_credentials_are_401(self, client, headers):
        response = client.get("/api/auth/me", headers=headers)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"

    def test_tampered_token_is_401(self, client):
        register(client, "alice")
        token = access_token(client)
        tampered = token[:-4] + ("aaaa" if not token.endswith("aaaa") else "bbbb")
        assert client.get("/api/auth/me", headers=auth(tampered)).status_code == 401

    def test_expired_token_is_401(self, client):
        expired = create_access_token(
            subject=1,
            username="test-admin",
            role="ADMIN",
            secret=jwt_secret(),
            now=utc_now() - timedelta(hours=2),
            expires_delta=timedelta(minutes=5),
        )
        response = client.get("/api/auth/me", headers=auth(expired))
        assert response.status_code == 401
        assert "expired" in response.json()["detail"].lower()

    def test_refresh_token_cannot_be_used_as_access_token(self, client):
        register(client, "alice")
        refresh = login(client, "alice").json()["refresh_token"]
        assert client.get("/api/auth/me", headers=auth(refresh)).status_code == 401

    def test_protected_endpoints_require_authentication(self, client):
        for path in ("/api/bins", "/api/readings", "/api/alerts", "/api/config",
                     "/api/analytics/overview", "/api/collection-routes", "/api/auth/me"):
            response = client.get(path, headers={"Authorization": ""})
            assert response.status_code == 401, f"{path} -> {response.status_code}"
        assert client.get("/api/health", headers={"Authorization": ""}).status_code == 200


class TestRefreshRotation:
    def test_rotation_revokes_the_old_token_and_reuse_kills_the_family(self, client):
        register(client, "alice")
        first = login(client, "alice").json()["refresh_token"]
        rotated = client.post("/api/auth/refresh", json={"refresh_token": first})
        assert rotated.status_code == 200, rotated.text
        second = rotated.json()["refresh_token"]
        assert second != first

        reuse = client.post("/api/auth/refresh", json={"refresh_token": first})
        assert reuse.status_code == 401
        # Reuse of a rotated token revokes the whole family.
        assert client.post("/api/auth/refresh", json={"refresh_token": second}).status_code == 401

    def test_invalid_refresh_token_is_401(self, client):
        response = client.post("/api/auth/refresh", json={"refresh_token": "x" * 40})
        assert response.status_code == 401

    def test_logout_revokes_the_family_and_is_idempotent(self, client):
        register(client, "alice")
        refresh = login(client, "alice").json()["refresh_token"]
        assert client.post("/api/auth/logout", json={"refresh_token": refresh}).status_code == 204
        assert client.post("/api/auth/refresh", json={"refresh_token": refresh}).status_code == 401
        assert client.post("/api/auth/logout", json={"refresh_token": refresh}).status_code == 204


class TestUserManagement:
    def test_admin_lists_and_updates_users(self, client):
        created = register(client, "bob").json()
        users = client.get("/api/auth/users")
        assert users.status_code == 200
        assert {"test-admin", "bob"} <= {row["username"] for row in users.json()}

        promoted = client.patch(f"/api/auth/users/{created['id']}", json={"role": "OPERATOR"})
        assert promoted.status_code == 200
        assert promoted.json()["role"] == "OPERATOR"

    def test_non_admin_cannot_manage_users(self, client):
        register(client, "alice")
        token = access_token(client)
        assert client.get("/api/auth/users", headers=auth(token)).status_code == 403
        assert (
            client.patch("/api/auth/users/1", json={"role": "ADMIN"}, headers=auth(token)).status_code
            == 403
        )

    def test_admin_cannot_change_own_privileges(self, client):
        own = client.get("/api/auth/me").json()
        assert client.patch(f"/api/auth/users/{own['id']}", json={"role": "VIEWER"}).status_code == 409
        assert client.patch(f"/api/auth/users/{own['id']}", json={"is_active": False}).status_code == 409

    def test_unknown_user_is_404(self, client):
        assert client.patch("/api/auth/users/999", json={"role": "VIEWER"}).status_code == 404


def test_last_active_admin_guard_at_service_level(client, db_session):
    """Defense in depth: the HTTP layer blocks self-changes first, but the
    service still refuses to remove the last active administrator."""
    from app.models import User
    from app.schemas.auth import UserUpdate
    from app.services.auth import AuthConflict, update_user

    target = db_session.scalar(select(User).where(User.username == "test-admin"))
    assert target is not None
    actor = User(id=999, username="ghost-admin", password_hash="x", role="ADMIN", is_active=True)
    with pytest.raises(AuthConflict):
        update_user(db_session, actor, target, UserUpdate(role="VIEWER"))

import secrets
from datetime import UTC, datetime, timedelta

import jwt
from fastapi.testclient import TestClient

from app.core.config import get_app_settings
from app.core.security import ALGORITHM
from tests.support import AccountFactory, AccountFixture


def test_register_login_and_read_current_user(client: TestClient) -> None:
    password = secrets.token_urlsafe(24)
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "LEARNER@example.com",
            "fullName": "FastAPI Learner",
            "password": password,
        },
    )

    assert register_response.status_code == 201
    assert register_response.json()["code"] == 0
    assert register_response.json()["message"] == "success"
    user_data = register_response.json()["data"]
    assert set(user_data) == {
        "id",
        "email",
        "fullName",
        "isActive",
        "isSuperuser",
        "createdAt",
        "updatedAt",
    }
    assert user_data["email"] == "learner@example.com"
    assert user_data["isSuperuser"] is False
    assert "password" not in user_data

    login_response = client.post(
        "/api/v1/auth/login/access-token",
        data={"username": "learner@example.com", "password": password},
    )

    assert login_response.status_code == 200
    assert set(login_response.json()) == {"access_token", "token_type", "expires_in"}
    token = login_response.json()["access_token"]
    me_response = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_response.status_code == 200
    assert me_response.json()["data"]["id"] == user_data["id"]


def test_duplicate_registration_has_stable_conflict_error(client: TestClient) -> None:
    password = secrets.token_urlsafe(24)
    payload = {"email": "duplicate@example.com", "password": password}

    assert client.post("/api/v1/auth/register", json=payload).status_code == 201
    response = client.post("/api/v1/auth/register", json=payload)

    assert response.status_code == 409
    assert response.json() == {
        "code": 10007,
        "data": None,
        "message": "A user with this email already exists",
    }


def test_invalid_credentials_return_401_and_bearer_challenge(
    client: TestClient,
    account_factory: AccountFactory,
) -> None:
    account = account_factory.create()

    response = client.post(
        "/api/v1/auth/login/access-token",
        data={"username": account.user.email, "password": secrets.token_urlsafe(24)},
    )

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["code"] == 10002
    assert response.json()["data"] is None


def test_login_rejects_oversized_credentials(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login/access-token",
        data={"username": "x" * 256, "password": "x" * 129},
    )

    assert response.status_code == 401
    assert response.json()["code"] == 10002


def test_inactive_user_cannot_log_in(
    client: TestClient,
    account_factory: AccountFactory,
) -> None:
    account = account_factory.create(is_active=False)

    response = client.post(
        "/api/v1/auth/login/access-token",
        data={"username": account.user.email, "password": account.password},
    )

    assert response.status_code == 403
    assert response.json()["code"] == 10004


def test_missing_token_uses_unified_error_contract(client: TestClient) -> None:
    response = client.get("/api/v1/users/me")

    assert response.status_code == 401
    assert response.json()["code"] == 10001
    assert response.json()["data"] is None
    assert response.headers["X-Request-ID"]


def test_malformed_token_uses_bearer_challenge(client: TestClient) -> None:
    response = client.get(
        "/api/v1/users/me",
        headers={"Authorization": "Bearer not-a-jwt"},
    )

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["code"] == 10001


def test_request_body_rejects_python_field_names(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "snake-case@example.com",
            "full_name": "Not part of the wire contract",
            "password": secrets.token_urlsafe(24),
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == 10009
    assert response.json()["data"] is None


def test_expired_and_wrong_signature_tokens_return_401(
    client: TestClient,
    user_account: AccountFixture,
) -> None:
    now = datetime.now(UTC)
    expired_token = jwt.encode(
        {
            "sub": str(user_account.user.id),
            "iat": int((now - timedelta(minutes=10)).timestamp()),
            "exp": int((now - timedelta(minutes=5)).timestamp()),
            "type": "access",
        },
        get_app_settings().secret_key.get_secret_value(),
        algorithm=ALGORITHM,
    )
    wrong_secret_token = jwt.encode(
        {
            "sub": str(user_account.user.id),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "type": "access",
        },
        secrets.token_urlsafe(32),
        algorithm=ALGORITHM,
    )

    for token in (expired_token, wrong_secret_token):
        response = client.get(
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert response.json()["code"] == 10001
        assert response.json()["data"] is None


def test_validation_error_exposes_safe_field_hint_without_leaking_input(
    client: TestClient,
) -> None:
    short_secret = "badpw1"
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "hint-check@example.com",
            "password": short_secret,
        },
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == 10009
    assert body["data"] is None
    assert "password:" in body["message"]
    assert short_secret not in response.text


def test_blank_full_name_normalizes_to_none_and_blank_password_is_rejected(
    client: TestClient,
) -> None:
    blank_password_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "blank-pw@example.com",
            "password": "        ",
        },
    )
    assert blank_password_response.status_code == 422
    assert blank_password_response.json()["code"] == 10009

    ok_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "blank-name@example.com",
            "fullName": "   ",
            "password": secrets.token_urlsafe(24),
        },
    )
    assert ok_response.status_code == 201
    assert ok_response.json()["data"]["fullName"] is None

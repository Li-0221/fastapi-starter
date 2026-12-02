import anyio
import httpx2
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_app_settings
from app.dependencies.database import get_database_manager
from app.main import app, create_app


def test_health_check(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "code": 0,
        "data": {"status": "ok"},
        "message": "success",
    }
    assert response.headers["X-Request-ID"]


def test_readiness_check_returns_ok(client: TestClient) -> None:
    response = client.get("/api/v1/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "code": 0,
        "data": {"status": "ok"},
        "message": "success",
    }
    assert response.headers["X-Request-ID"]


def test_readiness_check_returns_503_when_database_is_unavailable(
    client: TestClient,
) -> None:
    class FailingDatabaseManager:
        def ping(self) -> bool:
            return False

    previous_override = app.dependency_overrides.get(get_database_manager)
    app.dependency_overrides[get_database_manager] = lambda: FailingDatabaseManager()
    try:
        response = client.get("/api/v1/health/ready")
    finally:
        if previous_override is not None:
            app.dependency_overrides[get_database_manager] = previous_override
        else:
            app.dependency_overrides.pop(get_database_manager, None)

    assert response.status_code == 503
    assert response.headers["X-Request-ID"]
    assert response.json() == {
        "code": 10012,
        "data": None,
        "message": "Database is unavailable",
    }


def test_openapi_matches_put_and_path_runtime_contract(client: TestClient) -> None:
    schema = client.get("/api/v1/openapi.json").json()
    assert "delete" not in schema["paths"]["/api/v1/users/me"]
    assert "HTTPValidationError" not in schema["components"]["schemas"]
    assert "ValidationError" not in schema["components"]["schemas"]
    assert "ErrorResponse" in schema["components"]["schemas"]
    assert "422" not in schema["paths"]["/api/v1/health"]["get"]["responses"]
    assert (
        schema["paths"]["/api/v1/auth/register"]["post"]["responses"]["422"]["content"][
            "application/json"
        ]["schema"]["$ref"]
        == "#/components/schemas/ErrorResponse"
    )

    user_path = schema["paths"]["/api/v1/users/{userId}"]
    assert "put" in user_path
    assert "patch" not in user_path
    path_parameters = user_path["get"]["parameters"]
    assert [parameter["name"] for parameter in path_parameters] == ["userId"]

    update_schema = schema["components"]["schemas"]["UserPutRequest"]
    assert set(update_schema["required"]) == {
        "email",
        "fullName",
        "isActive",
        "isSuperuser",
    }
    assert "password" not in update_schema["required"]
    assert {"type": "null"} in update_schema["properties"]["fullName"]["anyOf"]

    self_update_schema = schema["components"]["schemas"]["UserSelfPutRequest"]
    assert set(self_update_schema["required"]) == {"email", "fullName"}
    assert "password" not in self_update_schema["properties"]

    password_path = schema["paths"]["/api/v1/users/me/password"]
    assert set(password_path) == {"put"}
    assert "204" in password_path["put"]["responses"]
    password_schema = schema["components"]["schemas"]["UserPasswordChangeRequest"]
    assert set(password_schema["required"]) == {"currentPassword", "newPassword"}

    list_parameters = schema["paths"]["/api/v1/users"]["get"]["parameters"]
    assert [parameter["name"] for parameter in list_parameters] == ["page", "pageSize"]


def test_cors_preflight_allows_configured_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_CORS_ORIGINS", "http://localhost:5173")
    get_app_settings.cache_clear()
    try:
        cors_app = create_app()
        with TestClient(cors_app) as cors_client:
            response = cors_client.options(
                "/api/v1/health",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "GET",
                },
            )
    finally:
        get_app_settings.cache_clear()

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.headers["X-Request-ID"]


def test_method_not_allowed_keeps_protocol_header(client: TestClient) -> None:
    response = client.post("/api/v1/health")

    assert response.status_code == 405
    assert response.headers["Allow"] == "GET"
    assert response.headers["X-Request-ID"]
    assert response.json() == {
        "code": 10010,
        "data": None,
        "message": "Method not allowed",
    }


def test_unexpected_error_has_safe_contract_and_request_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def raise_unexpected_error() -> None:
        raise RuntimeError

    app.add_api_route("/unexpected", raise_unexpected_error)
    test_route = app.router.routes[-1]

    async def request_unexpected_error() -> httpx2.Response:
        transport = httpx2.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx2.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as async_client:
            return await async_client.get("/unexpected")

    try:
        response = anyio.run(request_unexpected_error)
    finally:
        app.router.routes.remove(test_route)
        app.openapi_schema = None

    assert response.status_code == 500
    request_id = response.headers["X-Request-ID"]
    assert request_id
    assert response.json() == {
        "code": 10011,
        "data": None,
        "message": "An unexpected error occurred",
    }
    matching_records = [
        record
        for record in caplog.records
        if getattr(record, "request_id", None) == request_id
        and "error_type=RuntimeError" in record.getMessage()
    ]
    assert len(matching_records) == 1

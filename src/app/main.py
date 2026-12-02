from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import api_router
from app.core.config import get_app_settings, get_database_settings
from app.core.logging import configure_logging
from app.dependencies.database import get_database_manager
from app.exception_handlers import (
    handle_app_error,
    handle_http_error,
    handle_request_validation,
    handle_unexpected_error,
)
from app.exceptions import AppError
from app.middleware import RequestIdMiddleware
from app.schemas.common import ErrorResponse


def _install_custom_openapi(application: FastAPI) -> None:
    def custom_openapi() -> dict[str, Any]:
        if application.openapi_schema is not None:
            return application.openapi_schema

        schema = get_openapi(
            title=application.title,
            version=application.version,
            openapi_version=application.openapi_version,
            description=application.description,
            routes=application.routes,
        )
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        if "HTTPValidationError" in components:
            components["ErrorResponse"] = ErrorResponse.model_json_schema(
                ref_template="#/components/schemas/{model}",
            )
            components.pop("HTTPValidationError", None)
            components.pop("ValidationError", None)
            for path_item in schema.get("paths", {}).values():
                if not isinstance(path_item, dict):
                    continue
                for operation in path_item.values():
                    if not isinstance(operation, dict):
                        continue
                    responses = operation.get("responses")
                    if not isinstance(responses, dict):
                        continue
                    response_422 = responses.get("422")
                    if not isinstance(response_422, dict):
                        continue
                    json_content = response_422.get("content", {}).get("application/json")
                    if (
                        isinstance(json_content, dict)
                        and json_content.get("schema", {}).get("$ref")
                        == "#/components/schemas/HTTPValidationError"
                    ):
                        json_content["schema"] = {"$ref": "#/components/schemas/ErrorResponse"}

        application.openapi_schema = schema
        return schema

    application.openapi = custom_openapi  # type: ignore[method-assign]


@asynccontextmanager
async def application_lifespan(application: FastAPI) -> AsyncIterator[None]:
    manager = get_database_manager()
    try:
        yield
    finally:
        try:
            manager.dispose()
        finally:
            get_database_manager.cache_clear()


def create_app() -> FastAPI:
    settings = get_app_settings()
    configure_logging(settings.log_level)
    # 在启动边界校验必填数据库配置, 但不连接数据库, 也不自动执行 migration。
    get_database_settings()
    application = FastAPI(
        title=settings.name,
        version="0.1.0",
        openapi_url=f"{settings.api_v1_prefix}/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=application_lifespan,
    )
    if settings.cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials="*" not in settings.cors_origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    application.add_middleware(RequestIdMiddleware)
    application.add_exception_handler(AppError, handle_app_error)  # type: ignore[arg-type]
    application.add_exception_handler(
        RequestValidationError,
        handle_request_validation,  # type: ignore[arg-type]
    )
    application.add_exception_handler(
        StarletteHTTPException,
        handle_http_error,  # type: ignore[arg-type]
    )
    application.add_exception_handler(Exception, handle_unexpected_error)
    application.include_router(api_router, prefix=settings.api_v1_prefix)
    _install_custom_openapi(application)
    return application


app = create_app()

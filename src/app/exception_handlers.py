import logging
from uuid import uuid4

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse

from app.core.logging import request_id_context
from app.exceptions import AppError, ErrorCode
from app.schemas.common import ErrorResponse

logger = logging.getLogger(__name__)
_REQUEST_LOCATION_PREFIXES = frozenset({"body", "query", "path", "header", "cookie"})


def _resolve_request_id(request: Request) -> str:
    state_request_id = getattr(request.state, "request_id", None)
    if isinstance(state_request_id, str) and state_request_id:
        return state_request_id
    context_request_id = request_id_context.get()
    if context_request_id != "-":
        return context_request_id
    return str(uuid4())


def _format_validation_message(error: RequestValidationError) -> str:
    errors = error.errors()
    if not errors:
        return ErrorCode.VALIDATION_ERROR.default_message
    first = errors[0]
    loc = first.get("loc", ())
    if len(loc) > 1 and loc[0] in _REQUEST_LOCATION_PREFIXES and not isinstance(loc[1], int):
        field_parts = [str(part) for part in loc[1:]]
    else:
        field_parts = [str(part) for part in loc]
    field_path = ".".join(field_parts)
    # 仅输出字段位置和校验原因, 不回显客户端原始输入值, 避免密码等敏感内容进入错误响应。
    detail = str(first.get("msg", ErrorCode.VALIDATION_ERROR.default_message))
    return f"{field_path}: {detail}" if field_path else detail


def error_json_response(
    *,
    status_code: int,
    code: ErrorCode,
    request_id: str,
    message: str | None = None,
) -> JSONResponse:
    response = ErrorResponse(
        code=code.business_code,
        message=message if message is not None else code.default_message,
    )
    # 这里才是真正交给 Starlette 的 JSON 序列化边界, 因此显式使用公开 alias。
    content = response.model_dump(mode="json", by_alias=True)
    json_response = JSONResponse(status_code=status_code, content=content)
    # 未处理异常由最外层错误中间件生成响应, 可能绕过 RequestIdMiddleware 的返回路径。
    json_response.headers["X-Request-ID"] = request_id
    if status_code == 401:
        json_response.headers["WWW-Authenticate"] = "Bearer"
    return json_response


async def handle_app_error(request: Request, error: AppError) -> JSONResponse:
    return error_json_response(
        status_code=error.code.http_status,
        code=error.code,
        request_id=_resolve_request_id(request),
        message=error.code.default_message,
    )


async def handle_request_validation(
    request: Request,
    error: RequestValidationError,
) -> JSONResponse:
    return error_json_response(
        status_code=ErrorCode.VALIDATION_ERROR.http_status,
        code=ErrorCode.VALIDATION_ERROR,
        request_id=_resolve_request_id(request),
        message=_format_validation_message(error),
    )


async def handle_http_error(
    request: Request,
    error: StarletteHTTPException,
) -> JSONResponse:
    message = "HTTP request failed"
    if error.status_code == 404:
        message = "Resource not found"
    if error.status_code == 405:
        message = "Method not allowed"
    response = error_json_response(
        status_code=error.status_code,
        code=ErrorCode.HTTP_ERROR,
        message=message,
        request_id=_resolve_request_id(request),
    )
    if error.headers is not None:
        # 只恢复 HTTP 协议必需的安全 header, 避免把框架异常中的任意 header 整包透传。
        for header_name, header_value in error.headers.items():
            if header_name.lower() in {"allow", "www-authenticate"}:
                response.headers[header_name] = header_value
    return response


async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
    request_id = _resolve_request_id(request)
    token = request_id_context.set(request_id)
    try:
        logger.exception(
            "unhandled_request_error method=%s path=%s error_type=%s",
            request.method,
            request.url.path,
            type(error).__name__,
        )
    finally:
        request_id_context.reset(token)
    return error_json_response(
        status_code=ErrorCode.INTERNAL_ERROR.http_status,
        code=ErrorCode.INTERNAL_ERROR,
        request_id=request_id,
    )

"""FastAPI entry point and shared request/error handling for IntentShop."""

import logging
import re
from collections.abc import Awaitable, Callable
from time import perf_counter
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.health import router as health_router
from app.errors import ErrorDetail, ErrorEnvelope, ErrorField
from app.structured_logging import create_access_logger

API_VERSION = "v1"
_VERSION_PATH = re.compile(r"^/api/(v[^/]+)(?:/|$)")
_REQUEST_ID_HEADER = "X-Request-ID"
_ERROR_RESPONSES = {
    status: {"model": ErrorEnvelope}
    for status in (400, 401, 403, 404, 405, 409, 422, 429, 500, 503)
}
_HTTP_ERRORS = {
    400: ("BAD_REQUEST", "The request could not be processed."),
    401: ("UNAUTHENTICATED", "Authentication is required."),
    403: ("FORBIDDEN", "The request is not permitted."),
    404: ("NOT_FOUND", "The requested resource was not found."),
    405: ("METHOD_NOT_ALLOWED", "The request method is not allowed."),
    409: ("CONFLICT", "The request conflicts with the current resource state."),
    422: ("VALIDATION_ERROR", "The request contains invalid fields."),
    429: ("RATE_LIMITED", "Too many requests. Try again later."),
    503: ("DEPENDENCY_UNAVAILABLE", "A required service is not ready."),
}
_VALIDATION_SOURCES = {"body", "query", "path", "header", "cookie"}


def _request_id(request: Request) -> str:
    request_id = getattr(request.state, "request_id", None)
    if request_id is None:
        request_id = uuid4().hex
        request.state.request_id = request_id
    return request_id


def _error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    retryable: bool = False,
    fields: list[ErrorField] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = _request_id(request)
    payload = ErrorEnvelope(
        error=ErrorDetail(
            code=code,
            message=message,
            retryable=retryable,
            request_id=request_id,
            fields=fields,
        )
    )
    response_headers = dict(headers or {})
    response_headers[_REQUEST_ID_HEADER] = request_id
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json", exclude_none=True),
        headers=response_headers,
    )


def _validation_fields(errors: list[dict[str, Any]]) -> list[ErrorField]:
    fields: list[ErrorField] = []
    for error in errors[:20]:
        location = list(error.get("loc", ()))
        if location and location[0] in _VALIDATION_SOURCES:
            location.pop(0)
        path = "".join(
            "/" + str(part).replace("~", "~0").replace("/", "~1")
            for part in location
        ) or "/"
        code = "REQUIRED" if error.get("type") == "missing" else "INVALID_FIELD"
        fields.append(ErrorField(path=path, code=code))
    return fields


def create_app(*, logger: logging.Logger | None = None) -> FastAPI:
    """Build an API instance with the same public error contract as production."""
    application = FastAPI(
        title="IntentShop API",
        version="0.1.0",
        description="Versioned API for the IntentShop application.",
        redoc_url=None,
        responses=_ERROR_RESPONSES,
    )
    application.include_router(health_router, prefix=f"/api/{API_VERSION}")
    access_logger = logger if logger is not None else create_access_logger()
    application.state.access_logger = access_logger
    logging.getLogger("uvicorn.access").disabled = True

    @application.middleware("http")
    async def request_id_and_api_version(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Assign a request ID, reject unsupported versions, and log safe metadata."""
        started = perf_counter()
        request.state.request_id = uuid4().hex
        status_code = 500
        try:
            match = _VERSION_PATH.match(request.url.path)
            if match and match.group(1) != API_VERSION:
                response = _error_response(
                    request,
                    status_code=404,
                    code="UNSUPPORTED_API_VERSION",
                    message="The requested API version is not supported.",
                )
            else:
                response = await call_next(request)
            status_code = response.status_code
            response.headers[_REQUEST_ID_HEADER] = request.state.request_id
            return response
        finally:
            route = request.scope.get("route")
            route_path = getattr(route, "path", "unmatched")
            access_logger.info(
                "http_request",
                extra={
                    "event": "http_request",
                    "request_id": request.state.request_id,
                    "method": request.method,
                    "route": route_path,
                    "status_code": status_code,
                    "duration_ms": (perf_counter() - started) * 1000,
                },
            )

    @application.exception_handler(RequestValidationError)
    async def request_validation_error(
        request: Request, exception: RequestValidationError
    ) -> JSONResponse:
        """Return field paths and stable codes, never submitted values."""
        return _error_response(
            request,
            status_code=422,
            code="VALIDATION_ERROR",
            message="The request contains invalid fields.",
            fields=_validation_fields(exception.errors()),
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_error(
        request: Request, exception: StarletteHTTPException
    ) -> JSONResponse:
        """Map HTTP errors to safe, stable public messages."""
        code, message = _HTTP_ERRORS.get(
            exception.status_code,
            ("BAD_REQUEST", "The request could not be processed."),
        )
        retryable = exception.status_code in {429, 503}
        if (
            exception.status_code == 503
            and isinstance(exception.detail, dict)
            and exception.detail.get("code") == "DATABASE_UNAVAILABLE"
        ):
            code = "DATABASE_UNAVAILABLE"
            message = "Database is not ready."
        return _error_response(
            request,
            status_code=exception.status_code,
            code=code,
            message=message,
            retryable=retryable,
            headers=exception.headers,
        )

    @application.exception_handler(Exception)
    async def internal_error(request: Request, _exception: Exception) -> JSONResponse:
        """Hide exception text and tracebacks from clients."""
        return _error_response(
            request,
            status_code=500,
            code="INTERNAL_ERROR",
            message="An unexpected error occurred.",
        )

    return application


app = create_app()

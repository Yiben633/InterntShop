"""FastAPI entry point and shared request/error handling for IntentShop."""

import logging
import re
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import iter_route_contexts
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import get_route_path
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.v1.admin_inventory import router as admin_inventory_router
from app.api.v1.admin_products import router as admin_products_router
from app.api.v1.auth import admin_router, profile_router
from app.api.v1.auth import router as auth_router
from app.api.v1.health import router as health_router
from app.database import dispose_database_engines
from app.errors import (
    REQUEST_ID_DOC,
    REQUEST_ID_HEADER,
    ErrorDetail,
    ErrorEnvelope,
    ErrorField,
    validation_fields,
)
from app.structured_logging import (
    create_access_logger,
    install_access_filter,
    send_response_start,
)

API_VERSION = "v1"
_VERSION_PATH = re.compile(r"^/api/(v[^/]+)(?:/|$)")
_INTERNAL_ERROR = ("INTERNAL_ERROR", "An unexpected error occurred.")
_PUBLIC_HEADERS = {401: "www-authenticate", 405: "allow", 429: "retry-after", 503: "retry-after"}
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


def _error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    retryable: bool = False,
    fields: list[ErrorField] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    request_id = request.state.request_id
    payload = ErrorEnvelope(
        error=ErrorDetail(
            code=code,
            message=message,
            retryable=retryable,
            request_id=request_id,
            fields=fields,
        )
    )
    response_headers = {
        name: value
        for name, value in (headers or {}).items()
        if name.lower() == _PUBLIC_HEADERS.get(status_code)
        and value.isascii()
        and value.isprintable()
    }
    # Error envelopes carry a per-request trace and can depend on the current session.
    response_headers["Cache-Control"] = "no-store"
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json", exclude_none=True),
        headers=response_headers,
    )


class _RequestMiddleware:
    """Correlate each response with exactly one log, including failed requests."""

    def __init__(self, app: ASGIApp, api: FastAPI, logger: logging.Logger) -> None:
        self.app = app
        self.logger = logger
        # Included routes expose the unprefixed path in scope["route"].
        self.templates = {
            id(ctx.original_route): ctx.path_format for ctx in iter_route_contexts(api.routes)
        }
        install_access_filter()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = perf_counter()
        request = Request(scope)
        request_id = request.state.request_id = uuid4().hex
        status = None
        failed = False

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
                await send_response_start(send, message)
            else:
                await send(message)

        try:
            match = _VERSION_PATH.match(get_route_path(scope))
            if match and match.group(1) != API_VERSION:
                response = _error_response(
                    request,
                    status_code=404,
                    code="UNSUPPORTED_API_VERSION",
                    message="The requested API version is not supported.",
                )
                await response(scope, receive, send_with_id)
            else:
                await self.app(scope, receive, send_with_id)
        except Exception:  # noqa: BLE001 - final HTTP boundary, never expose exception text
            # Starlette's outer error handler re-raises the original exception to Uvicorn.
            failed = True
            if status is not None:
                # An interrupted stream cannot be replaced with a second response.
                raise RuntimeError("API response interrupted") from None
            code, message = _INTERNAL_ERROR
            response = _error_response(request, status_code=500, code=code, message=message)
            await response(scope, receive, send_with_id)
        finally:
            self.logger.log(
                logging.ERROR if failed or status is None or status >= 500 else logging.INFO,
                "http_request",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "route": self.templates.get(id(scope.get("route")), "unmatched"),
                    "status_code": status or 500,
                    "duration_ms": (perf_counter() - started) * 1000,
                },
            )


@asynccontextmanager
async def _lifespan(_api: FastAPI) -> AsyncGenerator[None, None]:
    try:
        yield
    finally:
        dispose_database_engines()


def create_app(*, logger: logging.Logger | None = None) -> FastAPI:
    """Build an API instance with the same public error contract as production."""
    application = FastAPI(
        title="IntentShop API",
        version="0.1.0",
        description="Versioned API for the IntentShop application.",
        redoc_url=None,
        lifespan=_lifespan,
        responses={500: {"model": ErrorEnvelope, "headers": REQUEST_ID_DOC}},
    )
    application.include_router(auth_router, prefix=f"/api/{API_VERSION}")
    application.include_router(profile_router, prefix=f"/api/{API_VERSION}")
    application.include_router(admin_router, prefix=f"/api/{API_VERSION}")
    application.include_router(admin_products_router, prefix=f"/api/{API_VERSION}")
    application.include_router(admin_inventory_router, prefix=f"/api/{API_VERSION}")
    application.include_router(health_router, prefix=f"/api/{API_VERSION}")
    application.add_middleware(
        _RequestMiddleware, api=application, logger=logger or create_access_logger()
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
            fields=validation_fields(request, exception.errors()),
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exception: StarletteHTTPException) -> JSONResponse:
        """Map HTTP errors to safe, stable public messages."""
        code, message = _HTTP_ERRORS.get(
            exception.status_code,
            _INTERNAL_ERROR if exception.status_code >= 500 else _HTTP_ERRORS[400],
        )
        retryable = exception.status_code in {429, 503}
        if exception.status_code == 401 and exception.detail == "INVALID_CREDENTIALS":
            code, message = "INVALID_CREDENTIALS", "The email or password is incorrect."
        elif exception.status_code == 403 and exception.detail == "CSRF_VALIDATION_FAILED":
            code, message = "CSRF_VALIDATION_FAILED", "The request origin is not allowed."
        elif exception.status_code == 409 and exception.detail == "EMAIL_EXISTS":
            code, message = "EMAIL_EXISTS", "An account with this email already exists."
        elif (
            exception.status_code == 409
            and isinstance(exception.detail, dict)
            and exception.detail.get("code") == "SKU_EXISTS"
        ):
            code, message = "SKU_EXISTS", "A product with this SKU already exists."
        elif (
            exception.status_code == 409
            and isinstance(exception.detail, dict)
            and exception.detail.get("code") == "VERSION_CONFLICT"
        ):
            code, message = "VERSION_CONFLICT", "The product changed since it was read."
        elif (
            exception.status_code == 409
            and isinstance(exception.detail, dict)
            and exception.detail.get("code") in {
                "IDEMPOTENCY_CONFLICT",
                "INVENTORY_NOT_INITIALIZED",
                "STOCK_CONFLICT",
            }
        ):
            code = exception.detail["code"]
            message = {
                "IDEMPOTENCY_CONFLICT": "The idempotency key belongs to a different adjustment.",
                "INVENTORY_NOT_INITIALIZED": "The product has no inventory balance to adjust.",
                "STOCK_CONFLICT": "The requested adjustment is incompatible with current stock.",
            }[code]
        elif (
            exception.status_code == 422
            and isinstance(exception.detail, dict)
            and exception.detail.get("code") == "PUBLISH_REQUIREMENTS_FAILED"
        ):
            code, message = (
                "PUBLISH_REQUIREMENTS_FAILED",
                "A product needs a positive price and a valid category before publication.",
            )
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

    return application


app = create_app()

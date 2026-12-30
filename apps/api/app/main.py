"""FastAPI entry point for the IntentShop application backend."""

import re
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from app.api.v1.health import router as health_router

API_VERSION = "v1"
_VERSION_PATH = re.compile(r"^/api/(v[^/]+)(?:/|$)")

app = FastAPI(
    title="IntentShop API",
    version="0.1.0",
    description="Versioned API for the IntentShop application.",
    redoc_url=None,
)
app.include_router(health_router, prefix=f"/api/{API_VERSION}")


@app.middleware("http")
async def reject_unsupported_api_version(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Return a stable client error for requests to an unsupported API version."""
    match = _VERSION_PATH.match(request.url.path)
    if match and match.group(1) != API_VERSION:
        return JSONResponse(
            status_code=404,
            content={
                "error": {
                    "code": "UNSUPPORTED_API_VERSION",
                    "message": "The requested API version is not supported.",
                    "supported_versions": [API_VERSION],
                }
            },
        )
    return await call_next(request)

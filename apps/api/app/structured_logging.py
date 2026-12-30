"""Private-data-safe JSON logging for API request summaries."""

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import TextIO

from starlette.types import Message, Send

_METHODS = {"GET", "POST", "PATCH", "PUT", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT"}
_ROUTE = re.compile(r"^/[A-Za-z0-9_./{}-]{0,159}$")
_REQUEST_ID = re.compile(r"^[0-9a-f]{32}$")
_sending_api_headers = ContextVar("intentshop_sending_api_headers", default=False)


def _allow_other_access_logs(_record: logging.LogRecord) -> bool:
    return not _sending_api_headers.get()


def install_access_filter() -> None:
    """Uvicorn logs the raw URL during response.start. Leave other apps alone."""
    logging.getLogger("uvicorn.access").addFilter(_allow_other_access_logs)


async def send_response_start(send: Send, message: Message) -> None:
    token = _sending_api_headers.set(True)
    try:
        await send(message)
    finally:
        _sending_api_headers.reset(token)


class JsonEventFormatter(logging.Formatter):
    """Serialize only the fields approved for request log events."""

    def format(self, record: logging.LogRecord) -> str:
        method = getattr(record, "method", "")
        route = getattr(record, "route", "")
        request_id = getattr(record, "request_id", "")
        status_code = getattr(record, "status_code", 500)
        duration_ms = getattr(record, "duration_ms", 0.0)

        payload = {
            "timestamp": datetime.fromtimestamp(record.created, UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": "info" if record.levelno == logging.INFO else "error",
            "event": "http_request",
            "request_id": request_id if _REQUEST_ID.fullmatch(str(request_id)) else "unknown",
            "method": method if method in _METHODS else "OTHER",
            "route": route if _ROUTE.fullmatch(str(route)) else "unmatched",
            "status_code": status_code if isinstance(status_code, int) else 500,
            "duration_ms": round(float(duration_ms), 2),
        }
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def create_access_logger(stream: TextIO | None = None) -> logging.Logger:
    """Create an isolated logger that never serializes the message or exception."""
    # A per-app stream must not live forever in the global logger registry.
    logger = logging.Logger("intentshop.api", logging.INFO)  # noqa: LOG001
    logger.propagate = False
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonEventFormatter())
    logger.addHandler(handler)
    return logger

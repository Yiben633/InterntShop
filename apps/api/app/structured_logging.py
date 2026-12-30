"""Private-data-safe JSON logging for API request summaries."""

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import TextIO
from uuid import uuid4

_METHOD = re.compile(r"^[A-Z]{1,16}$")
_ROUTE = re.compile(r"^/[A-Za-z0-9_./{}-]{0,159}$")
_REQUEST_ID = re.compile(r"^[0-9a-f]{32}$")


class JsonEventFormatter(logging.Formatter):
    """Serialize only the fields approved for request log events."""

    def format(self, record: logging.LogRecord) -> str:
        method = getattr(record, "method", "")
        route = getattr(record, "route", "")
        request_id = getattr(record, "request_id", "")
        status_code = getattr(record, "status_code", 500)
        duration_ms = getattr(record, "duration_ms", 0.0)

        payload = {
            "timestamp": datetime.now(UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": "info" if record.levelno == logging.INFO else "error",
            "event": "http_request",
            "request_id": request_id if _REQUEST_ID.fullmatch(str(request_id)) else "unknown",
            "method": method if _METHOD.fullmatch(str(method)) else "OTHER",
            "route": route if _ROUTE.fullmatch(str(route)) else "unmatched",
            "status_code": status_code if isinstance(status_code, int) else 500,
            "duration_ms": round(float(duration_ms), 2),
        }
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def create_access_logger(stream: TextIO | None = None) -> logging.Logger:
    """Create an isolated logger that never serializes the message or exception."""
    logger = logging.getLogger(f"intentshop.api.{uuid4().hex}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(JsonEventFormatter())
    logger.addHandler(handler)
    return logger

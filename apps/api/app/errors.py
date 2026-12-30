"""Shared API error response models and helpers."""

from collections.abc import Sequence
from typing import Any, get_args, get_origin

from fastapi import Request
from pydantic import BaseModel, ConfigDict

REQUEST_ID_HEADER = "X-Request-ID"
REQUEST_ID_DOC = {
    REQUEST_ID_HEADER: {
        "description": "Server-generated request identifier.",
        "schema": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
    }
}


class ErrorField(BaseModel):
    """A safe, stable validation field reference."""

    model_config = ConfigDict(extra="forbid")

    path: str
    code: str


class ErrorDetail(BaseModel):
    """Public error data; internal exception details are never included."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    retryable: bool
    request_id: str
    fields: list[ErrorField] | None = None


class ErrorEnvelope(BaseModel):
    """The single response shape used for API errors."""

    model_config = ConfigDict(extra="forbid")

    error: ErrorDetail


def _public_path(request: Request, location: Sequence[Any]) -> str:
    """Only include declared field aliases and list indices, never arbitrary input keys."""
    route = request.scope.get("route")
    if not location or route is None:
        return "/"
    source, *parts = location
    if source == "body" and route.body_field:
        annotation = route.body_field.field_info.annotation
    elif source in {"query", "path", "header", "cookie"} and parts:
        params = getattr(route.dependant, f"{source}_params")
        return next(("/" + p.alias for p in params if p.alias == parts[0]), "/")
    else:
        return "/"

    path = ""
    for part in parts:
        if get_origin(annotation) is list and isinstance(part, int) and part >= 0:
            path += f"/{part}"
            annotation = next(iter(get_args(annotation)), None)
            continue
        if not isinstance(annotation, type) or not issubclass(annotation, BaseModel):
            break
        for name, field in annotation.model_fields.items():
            alias = field.alias or name
            if part == alias:
                path += "/" + alias.replace("~", "~0").replace("/", "~1")
                annotation = field.annotation
                break
        else:
            break
    return path or "/"


def validation_fields(request: Request, errors: Sequence[dict[str, Any]]) -> list[ErrorField]:
    return [
        ErrorField(
            path=_public_path(request, error.get("loc", ())),
            code="REQUIRED" if error.get("type") == "missing" else "INVALID_FIELD",
        )
        for error in errors[:20]
    ]

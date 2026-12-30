"""Shared API error response models and helpers."""

from pydantic import BaseModel, ConfigDict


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

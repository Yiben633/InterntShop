"""Process health endpoints for API v1."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]


@router.get("/health/live", response_model=HealthResponse, summary="Check process liveness")
def live() -> HealthResponse:
    """Confirm that the API process can serve requests."""
    return HealthResponse(status="ok")


@router.get("/health/ready", response_model=HealthResponse, summary="Check API readiness")
def ready() -> HealthResponse:
    """Confirm that the API is ready to serve its current stateless routes.

    Database connectivity is intentionally added in BE-003, when the API begins
    using PostgreSQL.
    """
    return HealthResponse(status="ok")

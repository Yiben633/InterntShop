"""Process and dependency health endpoints for API v1."""

from collections.abc import Generator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import DatabaseConfigurationError, get_db

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]


class HealthUnavailableDetail(BaseModel):
    code: Literal["DATABASE_UNAVAILABLE"]
    message: str


class HealthUnavailableResponse(BaseModel):
    detail: HealthUnavailableDetail


def readiness_session() -> Generator[Session, None, None]:
    """Translate database setup or query failures into a safe readiness error."""
    try:
        yield from get_db()
    except (DatabaseConfigurationError, SQLAlchemyError):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "DATABASE_UNAVAILABLE",
                "message": "Database is not ready.",
            },
        ) from None


@router.get("/health/live", response_model=HealthResponse, summary="Check process liveness")
def live() -> HealthResponse:
    """Confirm that the API process can serve requests."""
    return HealthResponse(status="ok")


@router.get(
    "/health/ready",
    response_model=HealthResponse,
    responses={503: {"model": HealthUnavailableResponse}},
    summary="Check API and database readiness",
)
def ready(session: Annotated[Session, Depends(readiness_session)]) -> HealthResponse:
    """Confirm the API can reach its selected database as the app role."""
    session.execute(text("SELECT 1")).scalar_one()
    return HealthResponse(status="ok")

"""Account registration API and validated authentication request contracts."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from argon2 import PasswordHasher
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, EmailStr, SecretStr, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.errors import REQUEST_ID_DOC, ErrorEnvelope
from app.models import User

router = APIRouter(
    prefix="/auth",
    tags=["authentication"],
    responses={
        409: {"model": ErrorEnvelope, "headers": REQUEST_ID_DOC},
        422: {"model": ErrorEnvelope, "headers": REQUEST_ID_DOC},
    },
)
password_hasher = PasswordHasher()


class RegistrationRequest(BaseModel):
    """Registration input validated before account creation or password hashing."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: SecretStr

    @field_validator("password")
    @classmethod
    def reject_blank_password(cls, value: SecretStr) -> SecretStr:
        """Reject empty and whitespace-only input without changing a valid secret."""
        if not value.get_secret_value().strip():
            raise ValueError("Password must contain a non-whitespace character.")
        return value


class RegistrationResponse(BaseModel):
    """Public account fields returned after registration."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    role: Literal["buyer"]
    created_at: datetime


@router.post(
    "/register",
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        201: {"headers": REQUEST_ID_DOC},
        409: {
            "model": ErrorEnvelope,
            "description": "An account with this email already exists.",
            "headers": REQUEST_ID_DOC,
        },
    },
    summary="Create a buyer account",
)
def register(
    payload: RegistrationRequest,
    session: Annotated[Session, Depends(get_db)],
) -> User:
    """Hash the supplied secret and create one buyer account."""
    user = User(
        email=str(payload.email),
        password_hash=password_hasher.hash(payload.password.get_secret_value()),
        role="buyer",
    )
    session.add(user)
    try:
        session.flush()
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail="The request conflicts with the current resource state.",
        ) from None
    return user

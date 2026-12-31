"""Account registration API and validated authentication request contracts."""

from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr, SecretStr, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.errors import REQUEST_ID_DOC, ErrorEnvelope
from app.models import User, UserSession

router = APIRouter(
    prefix="/auth",
    tags=["authentication"],
    responses={422: {"model": ErrorEnvelope, "headers": REQUEST_ID_DOC}},
)
profile_router = APIRouter(
    tags=["authentication"],
    responses={401: {"model": ErrorEnvelope, "headers": REQUEST_ID_DOC}},
)
password_hasher = PasswordHasher()
SESSION_COOKIE_NAME = "intentshop_session"
SESSION_LIFETIME = timedelta(hours=12)
_DUMMY_PASSWORD_HASH = password_hasher.hash("intentshop:unknown-account:timing-only")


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


class LoginRequest(BaseModel):
    """Login credentials; password text is kept secret in validation errors."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: SecretStr


class LoginResponse(BaseModel):
    """Minimal response; the session identifier is only sent as an HTTP cookie."""

    authenticated: Literal[True]


class LogoutResponse(BaseModel):
    """Minimal response returned after an idempotent logout request."""

    authenticated: Literal[False]


class ProfileResponse(BaseModel):
    """Public account fields returned by GET /me."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    role: Literal["buyer", "admin"]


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


@router.post(
    "/login",
    response_model=LoginResponse,
    responses={
        200: {"headers": REQUEST_ID_DOC},
        401: {
            "model": ErrorEnvelope,
            "description": "The email or password is incorrect.",
            "headers": REQUEST_ID_DOC,
        },
    },
    summary="Verify credentials and start a session",
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
) -> LoginResponse:
    """Verify credentials and issue one database-backed session cookie."""
    email_normalized = str(payload.email).lower()
    user = session.scalar(select(User).where(User.email_normalized == email_normalized))
    encoded_hash = user.password_hash if user is not None and user.password_hash else _DUMMY_PASSWORD_HASH
    try:
        password_matches: bool = password_hasher.verify(
            encoded_hash, payload.password.get_secret_value()
        )
    except (InvalidHashError, VerificationError):
        password_matches = False

    if user is None or user.password_hash is None or not password_matches:
        raise HTTPException(status_code=401) from None

    session_id = uuid4()
    expires_at = datetime.now(timezone.utc) + SESSION_LIFETIME
    session.add(UserSession(id=session_id, user_id=user.id, expires_at=expires_at))
    session.commit()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=str(session_id),
        max_age=int(SESSION_LIFETIME.total_seconds()),
        path="/",
        secure=request.url.scheme == "https",
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return LoginResponse(authenticated=True)


@router.post(
    "/logout",
    response_model=LogoutResponse,
    responses={200: {"headers": REQUEST_ID_DOC}},
    summary="Revoke the current session and clear its cookie",
)
def logout(
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
) -> LogoutResponse:
    """Revoke a supplied session once and safely accept repeated logout requests."""
    raw_session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if raw_session_id is not None:
        try:
            session_id = UUID(raw_session_id)
        except ValueError:
            pass
        else:
            session.execute(
                update(UserSession)
                .where(
                    UserSession.id == session_id,
                    UserSession.revoked_at.is_(None),
                )
                .values(revoked_at=func.statement_timestamp())
            )
            session.commit()

    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        secure=request.url.scheme == "https",
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return LogoutResponse(authenticated=False)


@profile_router.get(
    "/me",
    response_model=ProfileResponse,
    responses={
        200: {"headers": REQUEST_ID_DOC},
        401: {
            "model": ErrorEnvelope,
            "description": "An active session is required.",
            "headers": REQUEST_ID_DOC,
        },
    },
    summary="Return the current user's public profile",
)
def me(
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
) -> User:
    """Return a minimal profile only when its cookie identifies an active session."""
    raw_session_id = request.cookies.get(SESSION_COOKIE_NAME)
    try:
        session_id = UUID(raw_session_id or "")
    except ValueError:
        raise HTTPException(status_code=401) from None

    user = session.scalar(
        select(User)
        .join(UserSession, UserSession.user_id == User.id)
        .where(
            UserSession.id == session_id,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > func.statement_timestamp(),
        )
    )
    if user is None:
        raise HTTPException(status_code=401) from None

    response.headers["Cache-Control"] = "no-store"
    return user

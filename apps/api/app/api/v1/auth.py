"""Account registration, login, profile and session revocation."""

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import APIKeyCookie
from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    SecretStr,
    ValidatorFunctionWrapHandler,
    field_validator,
)
from sqlalchemy import DateTime, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import Session

from app.database import DatabaseConfigurationError, get_db
from app.errors import REQUEST_ID_DOC, ErrorEnvelope
from app.login_rate_limit import LoginAttemptLimiter
from app.models import User, UserSession
from app.security import require_same_origin

_ERROR = {"model": ErrorEnvelope, "headers": REQUEST_ID_DOC}
_ORIGIN_DOC = {
    "parameters": [
        {
            "in": "header",
            "name": "Origin",
            "required": True,
            "schema": {"type": "string"},
            "description": "One matching HTTP(S) origin. Missing or invalid values return 403.",
        }
    ]
}
profile_router = APIRouter(tags=["authentication"], responses={503: _ERROR})
password_hasher = PasswordHasher()
SESSION_COOKIE_NAME = "intentshop_session"
SESSION_LIFETIME = timedelta(hours=12)
SESSION_COOKIE_SECURE_ENV = "INTENTSHOP_SESSION_COOKIE_SECURE"
login_attempt_limiter = LoginAttemptLimiter()
_SESSION_COOKIE = APIKeyCookie(
    name=SESSION_COOKIE_NAME, scheme_name="SessionCookie", auto_error=False
)
_COOKIE_HEADERS = {**REQUEST_ID_DOC, "Set-Cookie": {"schema": {"type": "string"}}}
_DUMMY_PASSWORD_HASH = password_hasher.hash("intentshop:unknown-account:timing-only")


router = APIRouter(
    prefix="/auth",
    tags=["authentication"],
    responses={403: _ERROR, 503: _ERROR},
    dependencies=[Depends(require_same_origin)],
)


def _session_cookie_secure(request: Request) -> bool:
    """Select cookie transport policy, including TLS terminated at a reverse proxy."""
    policy = os.environ.get(SESSION_COOKIE_SECURE_ENV, "auto").strip().lower()
    if policy == "always":
        return True
    if policy == "auto":
        return request.url.scheme == "https"
    raise RuntimeError(f"{SESSION_COOKIE_SECURE_ENV} must be 'auto' or 'always'.")


@contextmanager
def _auth_session() -> Iterator[Session]:
    """Open storage only after input validation and cookie parsing."""
    try:
        yield from get_db()
    except (DatabaseConfigurationError, OperationalError, PoolTimeout):
        raise HTTPException(status_code=503) from None


def _session_id(
    request: Request, raw: Annotated[str | None, Depends(_SESSION_COOKIE)]
) -> UUID | None:
    """Accept only the canonical cookie format issued by login."""
    if not raw or len(raw) != 36:
        return None
    # A cookie dictionary loses duplicate names and strips quotes. Match the web bridge
    # before choosing a profile or revoking a session, including split Cookie headers.
    pairs = [
        part.strip()
        for header in request.headers.getlist("cookie")
        for part in header.split(";")
        if part.partition("=")[0].strip() == SESSION_COOKIE_NAME
    ]
    if pairs != [f"{SESSION_COOKIE_NAME}={raw}"]:
        return None
    try:
        value = UUID(raw)
    except ValueError:
        return None
    return value if str(value) == raw else None


class _Credentials(BaseModel):
    """Shared validation before either route touches the database or Argon2."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: SecretStr

    @field_validator("email", mode="before")
    @classmethod
    def require_plain_address(cls, value: object) -> object:
        # EmailStr also accepts display names, which would silently change the identifier.
        if isinstance(value, str) and ("<" in value or ">" in value):
            raise ValueError("Enter a single email address.")
        return value

    @field_validator("password")
    @classmethod
    def require_utf8(cls, value: SecretStr) -> SecretStr:
        # JSON can contain escaped lone surrogates that cannot be passed to Argon2.
        value.get_secret_value().encode("utf-8")
        return value


class RegistrationRequest(_Credentials):
    """Accept only public credentials; caller-selected role fields are forbidden."""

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


class LoginRequest(_Credentials):
    """Login credentials; password text is kept secret in validation errors."""

    @field_validator("email", mode="wrap")
    @classmethod
    def allow_fixture_identifiers(cls, value: object, handler: ValidatorFunctionWrapHandler) -> str:
        # DB-010 identities use a reserved domain. They still require a real stored hash.
        if isinstance(value, str):
            address = value.strip()
            if len(address) <= 254 and re.fullmatch(
                r"[a-z0-9_+-]+(?:\.[a-z0-9_+-]+)*@intentshop\.invalid", address, re.I | re.ASCII
            ):
                return address
        return handler(value)


def _login_attempt_key(email: str, request: Request) -> str:
    """Hash normalized email and trusted client address before keeping limiter state."""
    client_host = request.client.host if request.client is not None else "unknown"
    raw_key = f"{email}\0{client_host}".encode("utf-8")
    return sha256(raw_key).hexdigest()


class LoginResponse(BaseModel):
    """Minimal response; the session identifier is only sent as an HTTP cookie."""

    authenticated: Literal[True]


class ProfileResponse(BaseModel):
    """Public account fields returned by GET /me."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    role: Literal["buyer", "admin"]


class AdminAccessResponse(BaseModel):
    """Minimal response for the protected administration access check."""

    authorized: Literal[True]
    role: Literal["admin"]


def _active_profile(
    session_id: Annotated[UUID | None, Depends(_session_id)],
) -> ProfileResponse:
    """Load the caller's active database-backed identity from the session cookie."""
    if session_id is None:
        raise HTTPException(status_code=401)
    with _auth_session() as session:
        user = session.execute(
            select(User.id, User.email, User.role)
            .join(UserSession, UserSession.user_id == User.id)
            .where(
                UserSession.id == session_id,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > func.statement_timestamp(),
            )
        ).one_or_none()
    if user is None:
        raise HTTPException(status_code=401) from None
    return ProfileResponse.model_validate(user)


def require_admin(
    profile: Annotated[ProfileResponse, Depends(_active_profile)],
) -> ProfileResponse:
    """Require the active database identity to have the administrator role."""
    if profile.role != "admin":
        raise HTTPException(status_code=403)
    return profile


admin_router = APIRouter(
    prefix="/admin",
    tags=["administration"],
    dependencies=[Depends(require_admin)],
    responses={401: _ERROR, 403: _ERROR, 503: _ERROR},
)


@admin_router.get(
    "/access-check",
    response_model=AdminAccessResponse,
    responses={200: {"headers": REQUEST_ID_DOC}},
    summary="Confirm that the current session has administrator access",
)
def admin_access_check(response: Response) -> AdminAccessResponse:
    """Expose a minimal protected probe for role checks until admin resources exist."""
    response.headers["Cache-Control"] = "no-store"
    return AdminAccessResponse(authorized=True, role="admin")


@router.post(
    "/register",
    openapi_extra=_ORIGIN_DOC,
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        201: {"headers": REQUEST_ID_DOC},
        422: _ERROR,
        409: {
            "model": ErrorEnvelope,
            "description": "An account with this email already exists.",
            "headers": REQUEST_ID_DOC,
        },
    },
    summary="Create a buyer account",
)
def register(
    payload: RegistrationRequest, response: Response
) -> RegistrationResponse:
    """Hash the supplied secret and create one buyer account."""
    with _auth_session() as session, session.begin():
        user = session.execute(
            insert(User)
            .values(
                email=str(payload.email),
                password_hash=password_hasher.hash(payload.password.get_secret_value()),
                role="buyer",
            )
            .on_conflict_do_nothing(index_elements=[User.email_normalized])
            .returning(User.id, User.email, User.role, User.created_at)
        ).one_or_none()
        if user is None:
            raise HTTPException(status_code=409, detail="EMAIL_EXISTS")
        account = RegistrationResponse.model_validate(user)
    response.headers["Cache-Control"] = "no-store"
    return account


@router.post(
    "/login",
    openapi_extra=_ORIGIN_DOC,
    response_model=LoginResponse,
    responses={
        200: {"headers": _COOKIE_HEADERS},
        422: _ERROR,
        401: {
            "model": ErrorEnvelope,
            "description": "The email or password is incorrect.",
            "headers": REQUEST_ID_DOC,
        },
        429: {
            "model": ErrorEnvelope,
            "description": "Too many failed login attempts for this account and client.",
            "headers": {
                **REQUEST_ID_DOC,
                "Retry-After": {
                    "description": "Seconds to wait before retrying.",
                    "schema": {"type": "integer", "minimum": 1},
                },
            },
        },
    },
    summary="Verify credentials and start a session",
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
) -> LoginResponse:
    """Verify credentials and issue one database-backed session cookie."""
    cookie_secure = _session_cookie_secure(request)
    reservation = None
    try:
        with _auth_session() as session, session.begin():
            email = str(payload.email)
            # Unicode lowercasing can differ from Python's (e.g. Greek final sigma).
            # Keep the ASCII path free of SQL until a slot is available.
            normalized = (
                email.lower()
                if email.isascii()
                else session.execute(select(func.lower(email))).scalar_one()
            )
            attempt_key = _login_attempt_key(normalized, request)
            reservation, retry_after = login_attempt_limiter.reserve(attempt_key)
            if reservation is None:
                raise HTTPException(
                    status_code=429,
                    detail="RATE_LIMITED",
                    headers={"Retry-After": str(retry_after or 1)},
                )

            db_time = func.statement_timestamp(type_=DateTime(timezone=True)).label("db_time")
            account = session.execute(
                select(User.id, User.password_hash, db_time).where(
                    User.email_normalized == func.lower(email)
                )
            ).one_or_none()
            stored_hash = account.password_hash if account else None
            try:
                password_matches: bool = password_hasher.verify(
                    stored_hash or _DUMMY_PASSWORD_HASH,
                    payload.password.get_secret_value(),
                )
            except (InvalidHashError, VerificationError, UnicodeEncodeError):
                password_matches = False

            if account is None or not stored_hash or not password_matches:
                raise HTTPException(status_code=401, detail="INVALID_CREDENTIALS")

            session_id = uuid4()
            session.add(
                UserSession(
                    id=session_id, user_id=account.id, expires_at=account.db_time + SESSION_LIFETIME
                )
            )
    except BaseException as exception:
        if reservation is not None:
            if isinstance(exception, HTTPException) and exception.status_code == 401:
                login_attempt_limiter.record_failure(attempt_key, reservation)
            else:
                login_attempt_limiter.release(attempt_key, reservation)
        raise

    login_attempt_limiter.record_success(attempt_key, reservation)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=str(session_id),
        max_age=int(SESSION_LIFETIME.total_seconds()),
        path="/",
        secure=cookie_secure,
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return LoginResponse(authenticated=True)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses={204: {"headers": _COOKIE_HEADERS}},
    openapi_extra={**_ORIGIN_DOC, "security": [{}]},
    summary="Revoke the current session and clear its cookie",
)
def logout(
    request: Request,
    response: Response,
    session_id: Annotated[UUID | None, Depends(_session_id)],
) -> None:
    """Revoke a supplied session once and safely accept repeated logout requests."""
    cookie_secure = _session_cookie_secure(request)
    if session_id is not None:
        with _auth_session() as session, session.begin():
            session.execute(
                update(UserSession)
                .where(
                    UserSession.id == session_id,
                    UserSession.revoked_at.is_(None),
                    UserSession.expires_at > func.statement_timestamp(),
                )
                .values(revoked_at=func.statement_timestamp())
            )

    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        secure=cookie_secure,
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"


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
    response: Response,
    profile: Annotated[ProfileResponse, Depends(_active_profile)],
) -> ProfileResponse:
    """Return a minimal profile only when its cookie identifies an active session."""
    response.headers["Cache-Control"] = "no-store"
    return profile

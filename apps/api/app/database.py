"""Database settings and request-scoped SQLAlchemy sessions."""

from __future__ import annotations

import os
import re
from collections.abc import Generator, Mapping
from functools import lru_cache
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
LOCAL_ENV_FILE = WORKSPACE_ROOT / "infra" / ".env"
_CONNECTION_QUERY_OVERRIDES = {
    "dbname",
    "database",
    "user",
    "service",
    "options",
    "host",
    "hostaddr",
    "port",
}


class DatabaseConfigurationError(RuntimeError):
    """Raised when the selected local database URL is missing or inconsistent."""


def load_database_settings(
    env_file: Path = LOCAL_ENV_FILE,
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Read local settings first and let process environment variables override them."""
    values = {
        name: value
        for name, value in dotenv_values(env_file).items()
        if value is not None
    }
    values.update(dict(os.environ if environ is None else environ))
    return values


def resolve_database_url(settings: Mapping[str, str]) -> URL:
    """Validate and return the app-role URL selected by INTENTSHOP_DB_TARGET."""
    target = settings.get("INTENTSHOP_DB_TARGET", "dev").strip().lower()
    if target not in {"dev", "test"}:
        raise DatabaseConfigurationError("INTENTSHOP_DB_TARGET must be dev or test.")

    url_name = f"DATABASE_URL_{target.upper()}"
    raw_url = settings.get(url_name)
    if not raw_url:
        raise DatabaseConfigurationError(f"{url_name} is missing.")

    try:
        url = make_url(raw_url)
    except (ArgumentError, ValueError):
        raise DatabaseConfigurationError(f"{url_name} is invalid.") from None

    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise DatabaseConfigurationError(f"{url_name} must be a PostgreSQL URL.")

    expected_database = settings.get(
        f"POSTGRES_DB_{target.upper()}", f"intentshop_{target}"
    )
    app_role = settings.get("POSTGRES_APP_USER", "intentshop_app")
    privileged_roles = {
        settings.get("POSTGRES_USER", "intentshop"),
        settings.get("POSTGRES_MIGRATION_USER", "intentshop_migrator"),
    }
    if url.database != expected_database:
        raise DatabaseConfigurationError(f"{url_name} does not match the selected database.")
    if url.username != app_role or url.username in privileged_roles:
        raise DatabaseConfigurationError(f"{url_name} must use the application role.")
    if not url.password:
        raise DatabaseConfigurationError(f"{url_name} must include the application password.")
    if url.query.keys() & _CONNECTION_QUERY_OVERRIDES:
        raise DatabaseConfigurationError(f"{url_name} contains a connection override.")
    if (
        url.host in {"127.0.0.1", "localhost", "::1"}
        and "POSTGRES_PORT" in settings
        and str(url.port or 5432) != settings["POSTGRES_PORT"]
    ):
        raise DatabaseConfigurationError(f"{url_name} port differs from POSTGRES_PORT.")
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", expected_database):
        raise DatabaseConfigurationError("The selected database name is invalid.")

    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    return url


@lru_cache(maxsize=2)
def _session_factory_for_url(url: URL) -> sessionmaker[Session]:
    engine = create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )


def get_session_factory() -> sessionmaker[Session]:
    """Build or reuse the factory for the currently selected app database."""
    settings = load_database_settings()
    return _session_factory_for_url(resolve_database_url(settings))


def get_db() -> Generator[Session, None, None]:
    """Yield one Session per request and roll back any failed unit of work."""
    session = get_session_factory()()
    try:
        yield session
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()

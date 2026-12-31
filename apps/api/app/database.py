"""Database settings and request-scoped SQLAlchemy sessions."""

from __future__ import annotations

import os
import re
from collections import OrderedDict
from collections.abc import Generator, Mapping
from pathlib import Path
from threading import Lock

from dotenv import dotenv_values
from dotenv.variables import parse_variables
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
LOCAL_ENV_FILE = WORKSPACE_ROOT / "infra" / ".env"
_CONNECTION_QUERY_OVERRIDES = {
    "dbname",
    "database",
    "user",
    "password",
    "passfile",
    "connect_timeout",
    "service",
    "options",
    "host",
    "hostaddr",
    "port",
}
_IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,62}")
_SYSTEM_DATABASES = {"postgres", "template0", "template1"}


class DatabaseConfigurationError(RuntimeError):
    """Raised when the selected local database URL is missing or inconsistent."""


def load_database_settings(
    env_file: Path = LOCAL_ENV_FILE,
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Read local settings first and let process environment variables override them."""
    process = os.environ if environ is None else environ
    if process.get("PYTHON_DOTENV_DISABLED", "").lower() in {"1", "true", "yes", "on", "t", "y"}:
        return dict(process)
    try:
        raw = dotenv_values(env_file, interpolate=False, encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise DatabaseConfigurationError("Cannot read the database settings file.") from None

    # Resolve e.g. ${POSTGRES_PORT} with the same precedence as the final settings.
    values = dict(process)
    for name, value in raw.items():
        if value is not None and name not in process:
            values[name] = "".join(part.resolve(values) for part in parse_variables(value))
    return values


def resolve_database_url(settings: Mapping[str, str]) -> URL:
    """Validate and return the app-role URL selected by INTENTSHOP_DB_TARGET."""
    target = settings.get("INTENTSHOP_DB_TARGET", "dev").strip().lower()
    if target not in {"dev", "test"}:
        raise DatabaseConfigurationError("INTENTSHOP_DB_TARGET must be dev or test.")

    return _validated_url(settings, target, migration=False)


def resolve_migration_url(settings: Mapping[str, str], target: str) -> URL:
    """Alembic requires its own explicit target, independent of the running API."""
    if target not in {"dev", "test"}:
        raise DatabaseConfigurationError("Choose one migration target with -x target=dev or -x target=test.")
    return _validated_url(settings, target, migration=True)


def _validated_url(settings: Mapping[str, str], target: str, *, migration: bool) -> URL:
    prefix = "DATABASE_MIGRATION_URL" if migration else "DATABASE_URL"
    url_name = f"{prefix}_{target.upper()}"
    raw_url = settings.get(url_name)
    if not raw_url:
        raise DatabaseConfigurationError(f"{url_name} is missing.")

    try:
        url = make_url(raw_url)
    except (ArgumentError, ValueError):
        raise DatabaseConfigurationError(f"{url_name} is invalid.") from None

    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise DatabaseConfigurationError(f"{url_name} must be a PostgreSQL URL.")

    databases = {
        key: settings.get(f"POSTGRES_DB_{key.upper()}", f"intentshop_{key}")
        for key in ("dev", "test")
    }
    if databases["dev"] == databases["test"] or any(
        not _IDENTIFIER.fullmatch(name) or name in _SYSTEM_DATABASES for name in databases.values()
    ):
        raise DatabaseConfigurationError("Expected distinct, non-system dev and test databases.")
    app_role = settings.get("POSTGRES_APP_USER", "intentshop_app")
    migration_role = settings.get("POSTGRES_MIGRATION_USER", "intentshop_migrator")
    roles = {settings.get("POSTGRES_USER", "intentshop"), app_role, migration_role}
    if len(roles) != 3 or any(
        not _IDENTIFIER.fullmatch(role) or role.startswith("pg_") or role == "public"
        for role in roles
    ) or "postgres" in (app_role, migration_role):
        raise DatabaseConfigurationError("Expected distinct, valid admin, application and migration roles.")
    if url.database != databases[target]:
        raise DatabaseConfigurationError(f"{url_name} does not match the selected database.")
    role_type = "migration" if migration else "application"
    if url.username != (migration_role if migration else app_role):
        raise DatabaseConfigurationError(f"{url_name} must use the {role_type} role.")
    if not url.password:
        raise DatabaseConfigurationError(f"{url_name} must include the {role_type} password.")
    if any(key.lower() in _CONNECTION_QUERY_OVERRIDES for key in url.query):
        raise DatabaseConfigurationError(f"{url_name} contains a connection override.")
    if not url.host or (url.port is not None and not 1 <= url.port <= 65535):
        raise DatabaseConfigurationError(f"{url_name} requires a host and valid port.")
    if (
        url.host.lower() in {"127.0.0.1", "localhost", "::1"}
        and "POSTGRES_PORT" in settings
        and str(url.port or 5432) != settings["POSTGRES_PORT"]
    ):
        raise DatabaseConfigurationError(f"{url_name} port differs from POSTGRES_PORT.")

    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    return url


_factories: OrderedDict[URL, tuple[Engine, sessionmaker[Session]]] = OrderedDict()
_factory_lock = Lock()


def _session_factory_for_url(url: URL) -> sessionmaker[Session]:
    """Reuse the dev/test pools and close idle connections when a URL changes."""
    with _factory_lock:
        if url in _factories:
            _factories.move_to_end(url)
            return _factories[url][1]
        engine = create_engine(
            url, pool_pre_ping=True, hide_parameters=True, connect_args={"connect_timeout": 5}
        )
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        _factories[url] = (engine, factory)
        if len(_factories) > 2:
            _, (old_engine, _) = _factories.popitem(last=False)
            old_engine.dispose()
        return factory


def dispose_database_engines() -> None:
    """Release pooled connections at shutdown, after requests have finished."""
    with _factory_lock:
        for engine, _ in _factories.values():
            engine.dispose()
        _factories.clear()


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

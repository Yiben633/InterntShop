"""Alembic environment for the local IntentShop databases."""
from __future__ import annotations

import os
import re
from pathlib import Path

from alembic import context
from dotenv import dotenv_values
from sqlalchemy import MetaData, create_engine, pool, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

config = context.config
project_root = Path(config.config_file_name).resolve().parent
workspace_root = project_root.parent
local_settings = dotenv_values(workspace_root / "infra" / ".env")
settings = {key: value for key, value in local_settings.items() if value is not None}
settings.update(os.environ)

targets = [value[7:].lower() for value in context.get_x_argument() if value.startswith("target=")]
target = targets[0] if len(targets) == 1 else ""
if target not in {"dev", "test"}:
    raise RuntimeError("Choose one migration target with -x target=dev or -x target=test.")

url_key = f"DATABASE_MIGRATION_URL_{target.upper()}"
raw_url = settings.get(url_key)
if not raw_url:
    raise RuntimeError(
        f"{url_key} is missing. Copy infra/.env.example to infra/.env and set local passwords."
    )

migration_role = settings.get("POSTGRES_MIGRATION_USER", "intentshop_migrator")
app_role = settings.get("POSTGRES_APP_USER", "intentshop_app")
for name, role in (("POSTGRES_MIGRATION_USER", migration_role), ("POSTGRES_APP_USER", app_role)):
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", role):
        raise RuntimeError(f"{name} must use a lowercase PostgreSQL role name.")
if len({migration_role, app_role, settings.get("POSTGRES_USER", "intentshop")}) != 3:
    raise RuntimeError("Migration, application and admin roles must be different.")

databases = {key: settings.get(f"POSTGRES_DB_{key.upper()}", f"intentshop_{key}") for key in ("dev", "test")}
if databases["dev"] == databases["test"] or any(
    not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name) or name in {"postgres", "template0", "template1"}
    for name in databases.values()
):
    raise RuntimeError("Expected two distinct, non-reserved PostgreSQL database names.")
try:
    database_url = make_url(raw_url)
except (ArgumentError, ValueError):
    raise RuntimeError(f"Invalid PostgreSQL URL in {url_key}.") from None
if database_url.drivername not in {"postgresql", "postgresql+psycopg"}:
    raise RuntimeError(f"{url_key} must be a PostgreSQL URL.")
if (database_url.host in {"127.0.0.1", "localhost", "::1"}
        and "POSTGRES_PORT" in settings
        and str(database_url.port or 5432) != settings["POSTGRES_PORT"]):
    raise RuntimeError(f"{url_key} port differs from POSTGRES_PORT. Check the local Compose binding.")
if database_url.database != databases[target] or database_url.query.keys() & {
    "dbname", "database", "user", "service", "options", "host", "hostaddr", "port"
}:
    raise RuntimeError(f"{url_key} does not match the selected target or overrides connection settings.")
if database_url.username != migration_role:
    raise RuntimeError(f"{url_key} must connect as {migration_role!r}.")
if database_url.drivername == "postgresql":
    database_url = database_url.set(drivername="postgresql+psycopg")

# Future DB cards add their own SQLAlchemy metadata and revisions. This baseline
# deliberately creates no domain tables ahead of those cards.
target_metadata = MetaData()


def include_object(obj, name: str, type_: str, reflected: bool, compare_to) -> bool:
    # Alembic's own version table is control state, not application metadata.
    return not (type_ == "table" and name == "alembic_version")


def protect_version_table(*, ctx, **kwargs) -> None:
    # Apply in the revision transaction. Read-only commands must never repair ACLs.
    ctx.execute(
        f'REVOKE ALL PRIVILEGES ON TABLE public.alembic_version FROM PUBLIC, "{app_role}"'
    )


def run_migrations_offline() -> None:
    context.configure(
        url=database_url,
        on_version_apply=protect_version_table,
        target_metadata=target_metadata,
        include_object=include_object,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table_schema="public",
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(database_url, poolclass=pool.NullPool)
    with connectable.begin() as connection:
        identity = connection.execute(text(
            "SELECT current_database(), session_user, current_user, rolsuper "
            "FROM pg_roles WHERE rolname = current_user"
        )).one()
        if tuple(identity) != (databases[target], migration_role, migration_role, False):
            raise RuntimeError("Unexpected database or migration role. No migration was run.")
        context.configure(
            connection=connection,
            on_version_apply=protect_version_table,
            target_metadata=target_metadata,
            include_object=include_object,
            compare_type=True,
            version_table_schema="public",
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

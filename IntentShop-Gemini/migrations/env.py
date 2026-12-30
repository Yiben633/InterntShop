"""Alembic environment for the local IntentShop databases."""
from __future__ import annotations

import os
import re
from pathlib import Path

from alembic import context
from dotenv import dotenv_values
from sqlalchemy import MetaData, create_engine, pool
from sqlalchemy.engine import make_url


config = context.config
project_root = Path(config.config_file_name).resolve().parent
workspace_root = project_root.parent
local_settings = dotenv_values(workspace_root / "infra" / ".env")
settings = {key: value for key, value in local_settings.items() if value is not None}
settings.update(os.environ)

target = context.get_x_argument(as_dictionary=True).get("target", "").lower()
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
if migration_role == app_role:
    raise RuntimeError("Migration and application roles must be different.")

database_url = make_url(raw_url)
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


def revoke_app_access_to_version_table() -> str:
    return (
        "DO $$ BEGIN "
        "IF to_regclass('public.alembic_version') IS NOT NULL THEN "
        f"EXECUTE 'REVOKE ALL PRIVILEGES ON TABLE public.alembic_version FROM \"{app_role}\"'; "
        "END IF; END $$"
    )


def run_migrations_offline() -> None:
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        include_object=include_object,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table_schema="public",
    )
    with context.begin_transaction():
        context.run_migrations()
        context.execute(revoke_app_access_to_version_table())


def run_migrations_online() -> None:
    connectable = create_engine(database_url, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
            compare_type=True,
            version_table_schema="public",
        )
        with context.begin_transaction():
            context.run_migrations()
            context.execute(revoke_app_access_to_version_table())
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

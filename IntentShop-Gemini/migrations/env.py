"""Alembic environment for the local IntentShop databases."""
from __future__ import annotations

from pathlib import Path

from alembic import context
from app.database import load_database_settings, resolve_migration_url
from app.models import Base
from sqlalchemy import create_engine, pool, text

config = context.config
workspace_root = Path(config.config_file_name).resolve().parents[1]
settings = load_database_settings(workspace_root / "infra" / ".env")
targets = [value[7:].lower() for value in context.get_x_argument() if value.startswith("target=")]
target = targets[0] if len(targets) == 1 else ""
database_url = resolve_migration_url(settings, target)
migration_role = database_url.username
app_role = settings.get("POSTGRES_APP_USER", "intentshop_app")
config.attributes["app_role"] = app_role

# DB cards and later API models share one metadata registry so `alembic check`
# can compare the applied schema with the definitions used by the application.
target_metadata = Base.metadata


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
    connectable = create_engine(database_url, poolclass=pool.NullPool, connect_args={"connect_timeout": 5})
    with connectable.begin() as connection:
        identity = connection.execute(text(
            "SELECT current_database(), session_user, current_user, rolsuper "
            "FROM pg_roles WHERE rolname = current_user"
        )).one()
        if tuple(identity) != (database_url.database, migration_role, migration_role, False):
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

#!/usr/bin/env bash
set -Eeuo pipefail

database_dev="${POSTGRES_DB:?POSTGRES_DB must name the development database}"
database_test="${DATABASE_TEST:?DATABASE_TEST must name the test database}"
admin_role="${POSTGRES_USER:?POSTGRES_USER must be set}"
app_role="${POSTGRES_APP_USER:?POSTGRES_APP_USER must be set}"
app_password="${POSTGRES_APP_PASSWORD:?POSTGRES_APP_PASSWORD must be set}"
migration_role="${POSTGRES_MIGRATION_USER:?POSTGRES_MIGRATION_USER must be set}"
migration_password="${POSTGRES_MIGRATION_PASSWORD:?POSTGRES_MIGRATION_PASSWORD must be set}"

for role in "$app_role" "$migration_role"; do
  if [[ ! "$role" =~ ^[a-z][a-z0-9_]{0,62}$ ]]; then
    echo "Role names must use lowercase ASCII letters, digits, and underscores." >&2
    exit 1
  fi
done
if [[ "$app_role" == "$migration_role" ]]; then
  echo "Application and migration role names must differ." >&2
  exit 1
fi

psql_admin() {
  psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$admin_role" \
    --dbname "$1" --tuples-only --no-align --command "$2"
}

psql_app() {
  PGPASSWORD="$app_password" psql --no-psqlrc --set=ON_ERROR_STOP=1 \
    --host=127.0.0.1 --username "$app_role" --dbname "$1" \
    --tuples-only --no-align --command "$2"
}

psql_migration() {
  PGPASSWORD="$migration_password" psql --no-psqlrc --set=ON_ERROR_STOP=1 \
    --host=127.0.0.1 --username "$migration_role" --dbname "$1" \
    --tuples-only --no-align --command "$2"
}

baseline_marker=""
for database in "$database_dev" "$database_test"; do
  table_exists="$(psql_admin "$database" \
    "SELECT to_regclass('public.alembic_version') IS NOT NULL")"
  if [[ "$table_exists" != "t" ]]; then
    echo "Alembic version table is missing from $database; run upgrade head." >&2
    exit 1
  fi

  owner="$(psql_admin "$database" \
    "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid=to_regclass('public.alembic_version')")"
  if [[ "$owner" != "$migration_role" ]]; then
    printf 'Unexpected alembic_version owner in %s: %s\n' "$database" "$owner" >&2
    exit 1
  fi

  app_identity="$(psql_app "$database" "SELECT current_user")"
  migration_identity="$(psql_migration "$database" "SELECT current_user")"
  if [[ "$app_identity" != "$app_role" || "$migration_identity" != "$migration_role" ]]; then
    echo "Role TCP login did not match the configured app and migration identities." >&2
    exit 1
  fi

  app_acl="$(psql_admin "$database" \
    "SELECT has_table_privilege('$app_role', 'public.alembic_version', 'SELECT')::text || '|' || has_table_privilege('$app_role', 'public.alembic_version', 'INSERT')::text || '|' || has_table_privilege('$app_role', 'public.alembic_version', 'UPDATE')::text || '|' || has_table_privilege('$app_role', 'public.alembic_version', 'DELETE')::text")"
  if [[ "$app_acl" != "false|false|false|false" ]]; then
    printf 'Application role has unexpected Alembic table privileges in %s: %s\n' \
      "$database" "$app_acl" >&2
    exit 1
  fi
  if psql_app "$database" "SELECT version_num FROM public.alembic_version" >/dev/null 2>&1; then
    echo "Application role unexpectedly read alembic_version in $database." >&2
    exit 1
  fi

  marker="$(psql_migration "$database" \
    "SELECT COALESCE(string_agg(version_num, ',' ORDER BY version_num), '') FROM public.alembic_version")"
  if [[ -z "$marker" ]]; then
    echo "Alembic version table is empty in $database." >&2
    exit 1
  fi
  if [[ -n "$baseline_marker" && "$marker" != "$baseline_marker" ]]; then
    printf 'Migration marker differs between databases: %s vs %s\n' \
      "$baseline_marker" "$marker" >&2
    exit 1
  fi
  baseline_marker="$marker"
  printf 'PASS · %s · owner=%s; app cannot read/change Alembic marker; version=%s\n' \
    "$database" "$owner" "$marker"
done

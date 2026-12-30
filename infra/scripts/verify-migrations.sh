#!/usr/bin/env bash
set -Eeuo pipefail

source /opt/intentshop-scripts/postgres-common.bash
require_roles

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
    "SELECT has_table_privilege('$app_role', 'public.alembic_version',
        'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
      OR has_any_column_privilege('$app_role', 'public.alembic_version', 'SELECT,INSERT,UPDATE,REFERENCES')")"
  if [[ "$app_acl" != "f" ]]; then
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
  if [[ -z "$marker" || "$marker" == *,* ]]; then
    echo "Expected one Alembic revision in $database." >&2
    exit 1
  fi
  if [[ -n "${1:-}" && "$marker" != "$1" ]]; then
    printf 'Expected migration %s in %s, found %s.\n' "$1" "$database" "$marker" >&2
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

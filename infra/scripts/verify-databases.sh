#!/usr/bin/env bash
set -Eeuo pipefail

source /opt/intentshop-scripts/postgres-common.bash

schema_version_marker() {
  local database="$1"
  local version_table
  version_table="$(psql_admin "$database" \
    "SELECT to_regclass('public.alembic_version') IS NOT NULL")" || return 1
  if [[ "$version_table" != "t" ]]; then
    printf 'NO_SCHEMA_VERSION_TABLE\n'
    return
  fi
  psql_admin "$database" \
    "SELECT COALESCE(string_agg(version_num, ',' ORDER BY version_num), 'EMPTY') FROM public.alembic_version"
}

seen_dev="$(psql_admin "$database_dev" "SELECT current_database()")"
seen_test="$(psql_admin "$database_test" "SELECT current_database()")"
if [[ "$seen_dev" != "$database_dev" || "$seen_test" != "$database_test" ]]; then
  echo "Connected database did not match the requested environment." >&2
  exit 1
fi

version_dev="$(schema_version_marker "$database_dev")"
version_test="$(schema_version_marker "$database_test")"
if [[ "$version_dev" != "$version_test" ]]; then
  printf 'Schema version mismatch: dev=%s test=%s\n' "$version_dev" "$version_test" >&2
  exit 1
fi

printf 'PASS · dev database %s\n' "$seen_dev"
printf 'PASS · test database %s\n' "$seen_test"
printf 'PASS · schema version marker matches: %s\n' "$version_dev"

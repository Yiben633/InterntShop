#!/usr/bin/env bash
set -Eeuo pipefail

database_dev="${POSTGRES_DB:?POSTGRES_DB must name the development database}"
database_test="${DATABASE_TEST:?DATABASE_TEST must name the test database}"
database_user="${POSTGRES_USER:?POSTGRES_USER must be set}"

if [[ "$database_dev" == "$database_test" ]]; then
  echo "Development and test database names must differ." >&2
  exit 1
fi

psql_query() {
  psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$database_user" \
    --dbname "$1" --tuples-only --no-align --command "$2"
}

schema_version_marker() {
  local database="$1"
  local version_table
  version_table="$(psql_query "$database" \
    "SELECT to_regclass('public.alembic_version') IS NOT NULL")"
  if [[ "$version_table" != "t" ]]; then
    printf 'NO_SCHEMA_VERSION_TABLE\n'
    return
  fi
  psql_query "$database" \
    "SELECT COALESCE(string_agg(version_num, ',' ORDER BY version_num), 'EMPTY') FROM public.alembic_version"
}

seen_dev="$(psql_query "$database_dev" "SELECT current_database()")"
seen_test="$(psql_query "$database_test" "SELECT current_database()")"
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

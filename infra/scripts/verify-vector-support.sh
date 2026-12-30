#!/usr/bin/env bash
set -Eeuo pipefail

database_dev="${POSTGRES_DB:?POSTGRES_DB must name the development database}"
database_test="${DATABASE_TEST:?DATABASE_TEST must name the test database}"
database_user="${POSTGRES_USER:?POSTGRES_USER must be set}"
blocked=0

psql_admin() {
  psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$database_user" \
    --dbname "$1" --tuples-only --no-align --command "$2"
}

for database in "$database_dev" "$database_test"; do
  available_version="$(psql_admin "$database" \
    "SELECT COALESCE(default_version, '') FROM pg_available_extensions WHERE name='vector'")"
  if [[ -z "$available_version" ]]; then
    printf 'BLOCKED · %s · pgvector files are unavailable in this PostgreSQL image; no vector index was attempted.\n' \
      "$database" >&2
    blocked=1
    continue
  fi

  installed_version="$(psql_admin "$database" \
    "SELECT COALESCE(extversion, '') FROM pg_extension WHERE extname='vector'")"
  if [[ -z "$installed_version" ]]; then
    printf 'BLOCKED · %s · pgvector %s is available but not enabled in this database; enable it before vector indexing.\n' \
      "$database" "$available_version" >&2
    blocked=1
    continue
  fi

  vector_type="$(psql_admin "$database" \
    "SELECT EXISTS (SELECT 1 FROM pg_type t JOIN pg_extension e ON e.extnamespace=t.typnamespace WHERE e.extname='vector' AND t.typname='vector')")"
  if [[ "$vector_type" != "t" ]]; then
    printf 'BLOCKED · %s · installed pgvector %s does not expose its vector type; no vector index was attempted.\n' \
      "$database" "$installed_version" >&2
    blocked=1
    continue
  fi

  vector_operator="$(psql_admin "$database" \
    "SELECT ('[1,0]'::vector <-> '[1,0]'::vector) = 0")"
  if [[ "$vector_operator" != "t" ]]; then
    printf 'BLOCKED · %s · installed pgvector %s cannot execute its vector distance operator; no vector index was attempted.\n' \
      "$database" "$installed_version" >&2
    blocked=1
    continue
  fi

  printf 'PASS · %s · pgvector %s installed; vector type/operator available; no index DDL run.\n' \
    "$database" "$installed_version"
done

if [[ "$blocked" -ne 0 ]]; then
  exit 2
fi

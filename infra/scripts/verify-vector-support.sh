#!/usr/bin/env bash
set -Eeuo pipefail

source /opt/intentshop-scripts/postgres-common.bash
require_roles
blocked=0

for database in "$database_dev" "$database_test"; do
  available_version="$(psql_app "$database" \
    "SELECT COALESCE(default_version, '') FROM pg_available_extensions WHERE name='vector'")"
  if [[ -z "$available_version" ]]; then
    printf 'BLOCKED · %s · pgvector files are unavailable in this PostgreSQL image; no vector index was attempted.\n' \
      "$database" >&2
    blocked=1
    continue
  fi

  installed_version="$(psql_app "$database" \
    "SELECT COALESCE(extversion, '') FROM pg_extension WHERE extname='vector'")"
  if [[ -z "$installed_version" ]]; then
    printf 'BLOCKED · %s · pgvector %s is available but not enabled in this database; enable it before vector indexing.\n' \
      "$database" "$available_version" >&2
    blocked=1
    continue
  fi

  vector_type="$(psql_app "$database" \
    "SELECT EXISTS (
       SELECT 1 FROM pg_depend d JOIN pg_extension e ON e.oid = d.refobjid
       WHERE d.classid = 'pg_type'::regclass AND d.objid = to_regtype('vector')
         AND d.refclassid = 'pg_extension'::regclass AND d.deptype = 'e' AND e.extname = 'vector')")"
  if [[ "$vector_type" != "t" ]]; then
    printf 'BLOCKED · %s · installed pgvector %s has no visible vector type for the application; no vector index was attempted.\n' \
      "$database" "$installed_version" >&2
    blocked=1
    continue
  fi

  if ! vector_operator="$(psql_app "$database" \
    "SELECT ('[1,0]'::vector <-> '[1,0]'::vector) = 0
        AND ('[0,0]'::vector <-> '[3,4]'::vector) = 5")" || [[ "$vector_operator" != "t" ]]; then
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

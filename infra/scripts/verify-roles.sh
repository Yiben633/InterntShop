#!/usr/bin/env bash
set -Eeuo pipefail

source /opt/intentshop-scripts/postgres-common.bash
require_roles
require_test_target

# Fail on a connection error or SQL typo. Only insufficient_privilege is expected.
expect_denied() {
  local message
  if message="$(psql_app "$database" "BEGIN; $1; ROLLBACK" 2>&1)"; then
    echo "Application unexpectedly allowed to run $1" >&2
    exit 1
  elif [[ "$message" != *"42501:"* ]]; then
    printf 'Unexpected error checking %s: %s\n' "$1" "$message" >&2
    exit 1
  fi
}

for role in "$app_role" "$migration_role"; do
  restricted="$(psql_admin postgres \
    "SELECT rolcanlogin AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolinherit
        OR rolreplication OR rolbypassrls OR has_database_privilege(rolname, 'postgres', 'CONNECT')
        OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member = pg_roles.oid))
     FROM pg_roles WHERE rolname = '$role'")"
  if [[ "$restricted" != t ]]; then
    echo "Expected a restricted login without role memberships: $role" >&2
    exit 1
  fi
done

if psql_app postgres "SELECT 1" >/dev/null 2>&1 ||
   psql_migration postgres "SELECT 1" >/dev/null 2>&1; then
  echo "App and migration roles must not connect to the postgres maintenance database." >&2
  exit 1
fi

privileges() {
  psql_admin "$database" \
    "SELECT has_database_privilege('$1', current_database(), 'CONNECT'),
            has_schema_privilege('$1', 'public', 'USAGE'),
            has_schema_privilege('$1', 'public', 'CREATE'),
            has_database_privilege('$1', current_database(), 'CREATE'),
            has_database_privilege('$1', current_database(), 'TEMPORARY')"
}

for database in "$database_dev" "$database_test"; do
  psql_app "$database" "SELECT 1" >/dev/null
  app_privileges="$(privileges "$app_role")"
  migration_privileges="$(privileges "$migration_role")"
  if [[ "$app_privileges" != "t|t|f|f|f" || "$migration_privileges" != "t|t|t|f|f" ]]; then
    printf 'Unexpected privileges in %s: app=%s migration=%s\n' \
      "$database" "$app_privileges" "$migration_privileges" >&2
    exit 1
  fi

  # Only remove a table created by this invocation, including on a failed assertion.
  probe="db002_privilege_probe_${BASHPID}_${RANDOM}"
  psql_migration "$database" \
    "CREATE TABLE public.$probe (id serial PRIMARY KEY, label text NOT NULL);
     ALTER TABLE public.$probe ADD COLUMN migration_marker integer;
     INSERT INTO public.$probe(label) VALUES ('migration')" >/dev/null
  trap 'psql_migration "$database" "DROP TABLE public.$probe" >/dev/null' EXIT

  expect_denied "CREATE TABLE public.${probe}_new (id integer)"
  expect_denied "CREATE SCHEMA ${probe}_schema"
  expect_denied "CREATE TEMP TABLE ${probe}_temp (id integer)"
  expect_denied "ALTER TABLE public.$probe ADD COLUMN forbidden integer"
  expect_denied "DROP TABLE public.$probe"
  expect_denied "TRUNCATE public.$probe"
  expect_denied "SELECT setval('public.${probe}_id_seq', 1)"

  # SERIAL calls nextval as the app, so this also checks the default sequence ACL.
  if [[ "$(psql_app "$database" \
    "INSERT INTO public.$probe(label) VALUES ('application');
     UPDATE public.$probe SET label='updated' WHERE label='application';
     DELETE FROM public.$probe WHERE label='updated';
     SELECT label FROM public.$probe")" != $'INSERT 0 1\nUPDATE 1\nDELETE 1\nmigration' ]]; then
    echo "Unexpected application CRUD results in $database." >&2
    exit 1
  fi
  psql_migration "$database" "DROP TABLE public.$probe" >/dev/null
  trap - EXIT
  printf 'PASS · %s · app CRUD allowed, DDL/TRUNCATE/setval denied, migration DDL allowed.\n' "$database"
done

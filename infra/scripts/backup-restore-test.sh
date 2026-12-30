#!/usr/bin/env bash
set -Eeuo pipefail

database_dev="${POSTGRES_DB:?POSTGRES_DB must name the development database}"
database_test="${DATABASE_TEST:?DATABASE_TEST must name the test database}"
admin_role="${POSTGRES_USER:?POSTGRES_USER must be set}"
migration_role="${POSTGRES_MIGRATION_USER:?POSTGRES_MIGRATION_USER must be set}"
migration_password="${POSTGRES_MIGRATION_PASSWORD:?POSTGRES_MIGRATION_PASSWORD must be set}"
restore_database="db005_restore_$$"
probe_table="db005_backup_probe"
work_dir="$(mktemp -d "${TMPDIR:-/tmp}/intentshop-db005.XXXXXX")"
archive="$work_dir/intentshop_test.dump"
probe_created=0
restore_created=0

for database in "$database_dev" "$database_test"; do
  if [[ ! "$database" =~ ^[a-z][a-z0-9_]{0,62}$ ]]; then
    echo "Database names must use lowercase ASCII letters, digits, and underscores." >&2
    exit 1
  fi
done
if [[ "$database_dev" == "$database_test" ]]; then
  echo "Development and test databases must differ." >&2
  exit 1
fi

psql_admin() {
  psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$admin_role" \
    --dbname "$1" --tuples-only --no-align --command "$2"
}

psql_migration() {
  PGPASSWORD="$migration_password" psql --no-psqlrc --set=ON_ERROR_STOP=1 \
    --host=127.0.0.1 --username "$migration_role" --dbname "$1" \
    --tuples-only --no-align --command "$2"
}

cleanup() {
  local status=$?
  trap - EXIT
  if [[ "$probe_created" -eq 1 ]] &&
     ! psql_migration "$database_test" "DROP TABLE IF EXISTS public.$probe_table" >/dev/null 2>&1; then
    echo "Could not remove the temporary source probe table." >&2
    status=1
  fi
  if [[ "$restore_created" -eq 1 ]] &&
     ! dropdb --if-exists --force --username "$admin_role" \
       --maintenance-db "$database_dev" "$restore_database" >/dev/null 2>&1; then
    echo "Could not remove the temporary restore database $restore_database." >&2
    status=1
  fi
  if ! rm -rf -- "$work_dir"; then
    echo "Could not remove the temporary backup archive directory." >&2
    status=1
  fi
  exit "$status"
}
trap cleanup EXIT

probe_exists="$(psql_admin "$database_test" \
  "SELECT to_regclass('public.$probe_table') IS NOT NULL")"
if [[ "$probe_exists" != "f" ]]; then
  echo "Refusing to overwrite an existing $probe_table in $database_test." >&2
  exit 1
fi
restore_exists="$(psql_admin postgres \
  "SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname='$restore_database')")"
if [[ "$restore_exists" != "f" ]]; then
  echo "Refusing to overwrite an existing restore database $restore_database." >&2
  exit 1
fi

psql_migration "$database_test" \
  "CREATE TABLE public.$probe_table (probe_key text PRIMARY KEY, payload text NOT NULL); INSERT INTO public.$probe_table VALUES ('db005-proof', 'backup-restore-source-check')"
probe_created=1
source_marker="$(psql_admin "$database_test" \
  "SELECT COALESCE(string_agg(version_num, ',' ORDER BY version_num), '') FROM public.alembic_version")"
source_probe="$(psql_migration "$database_test" \
  "SELECT probe_key || '|' || payload FROM public.$probe_table")"
source_tables="$(psql_admin "$database_test" \
  "SELECT COALESCE(string_agg(tablename, ',' ORDER BY tablename), '') FROM pg_tables WHERE schemaname='public'")"
source_oid="$(psql_admin postgres \
  "SELECT oid FROM pg_database WHERE datname='$database_test'")"
if [[ -z "$source_marker" || "$source_probe" != "db005-proof|backup-restore-source-check" || -z "$source_oid" ]]; then
  echo "Source verification data is incomplete; refusing to create the archive." >&2
  exit 1
fi

pg_dump --format=custom --no-owner --no-acl --file "$archive" \
  --username "$admin_role" --dbname "$database_test"
if [[ ! -s "$archive" ]]; then
  echo "pg_dump did not create a nonempty custom archive." >&2
  exit 1
fi
pg_restore --list "$archive" >/dev/null

createdb --username "$admin_role" --maintenance-db "$database_dev" \
  --owner "$admin_role" "$restore_database"
restore_created=1
pg_restore --exit-on-error --no-owner --no-acl --username "$admin_role" \
  --dbname "$restore_database" "$archive"

restored_marker="$(psql_admin "$restore_database" \
  "SELECT COALESCE(string_agg(version_num, ',' ORDER BY version_num), '') FROM public.alembic_version")"
restored_probe="$(psql_admin "$restore_database" \
  "SELECT probe_key || '|' || payload FROM public.$probe_table")"
restored_tables="$(psql_admin "$restore_database" \
  "SELECT COALESCE(string_agg(tablename, ',' ORDER BY tablename), '') FROM pg_tables WHERE schemaname='public'")"
source_marker_after="$(psql_admin "$database_test" \
  "SELECT COALESCE(string_agg(version_num, ',' ORDER BY version_num), '') FROM public.alembic_version")"
source_probe_after="$(psql_migration "$database_test" \
  "SELECT probe_key || '|' || payload FROM public.$probe_table")"
source_tables_after="$(psql_admin "$database_test" \
  "SELECT COALESCE(string_agg(tablename, ',' ORDER BY tablename), '') FROM pg_tables WHERE schemaname='public'")"
source_oid_after="$(psql_admin postgres \
  "SELECT oid FROM pg_database WHERE datname='$database_test'")"

if [[ "$restored_marker" != "$source_marker" ||
      "$restored_probe" != "$source_probe" ||
      "$restored_tables" != "$source_tables" ||
      "$source_marker_after" != "$source_marker" ||
      "$source_probe_after" != "$source_probe" ||
      "$source_tables_after" != "$source_tables" ||
      "$source_oid_after" != "$source_oid" ]]; then
  echo "Restored copy or source database did not match its pre-restore verification snapshot." >&2
  exit 1
fi

printf 'PASS · custom archive restored to %s\n' "$restore_database"
printf 'PASS · source and copy match · tables=%s · schema=%s · probe=%s\n' \
  "$source_tables" "$source_marker" "$source_probe"
printf 'PASS · source OID %s and contents remained unchanged; temporary objects will be removed\n' \
  "$source_oid"

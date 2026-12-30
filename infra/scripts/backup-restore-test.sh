#!/usr/bin/env bash
set -Eeuo pipefail

source /opt/intentshop-scripts/postgres-common.bash
require_test_target

# Compare the existing public tables, including empty tables, without writing to
# the source database or printing row contents. Intended for the small test DB.
snapshot() {
  PGOPTIONS='-c default_transaction_read_only=on' psql -XwAtq --set=ON_ERROR_STOP=1 \
    --username "$admin_role" --dbname "$1" <<'SQL' | sha256sum
SET timezone TO 'UTC';
SELECT json_build_array(tablename, tableowner)::text
FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename COLLATE "C";
SELECT format(
  'SELECT json_build_array(%L, row_to_json(t))::text COLLATE "C" FROM public.%I t ORDER BY 1',
  tablename, tablename)
FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename COLLATE "C" \gexec
SQL
}

marker() {
  psql_admin "$1" "SELECT string_agg(version_num, ',' ORDER BY version_num) FROM public.alembic_version"
}

source_oid="$(psql_admin postgres "SELECT oid FROM pg_database WHERE datname='$database_test'")"
source_marker="$(marker "$database_test")"
if [[ -z "$source_oid" || -z "$source_marker" ]]; then
  echo "Expected a migrated test database." >&2
  exit 1
fi
source_data="$(snapshot "$database_test")"
restore_database="db005_restore_${BASHPID}_${RANDOM}"
if [[ "$restore_database" == "$database_dev" || "$restore_database" == "$database_test" ]]; then
  echo "Refusing to restore over dev or test." >&2
  exit 1
fi

restore_created=0
umask 077
work_dir="$(mktemp -d "${TMPDIR:-/tmp}/intentshop-db005.XXXXXX")"
archive="$work_dir/test.dump"
cleanup() {
  local status=$?
  trap - EXIT
  if [[ "$restore_created" -eq 1 ]] && ! dropdb --if-exists --force \
      --username "$admin_role" --maintenance-db postgres "$restore_database"; then
    echo "Could not remove temporary database $restore_database." >&2
    status=1
  fi
  rm -f -- "$archive" || status=1
  rmdir -- "$work_dir" || status=1
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

pg_dump --format=custom --file "$archive" --username "$admin_role" --dbname "$database_test"
pg_restore --list "$archive" >/dev/null

# createdb refuses an existing name. Only arm database cleanup after it succeeds.
createdb --username "$admin_role" --maintenance-db postgres --template template0 "$restore_database"
restore_created=1
psql_admin postgres "REVOKE CONNECT ON DATABASE \"$restore_database\" FROM PUBLIC" >/dev/null
pg_restore --exit-on-error --single-transaction --username "$admin_role" \
  --dbname "$restore_database" "$archive"

restored_marker="$(marker "$restore_database")"
restored_data="$(snapshot "$restore_database")"
source_oid_after="$(psql_admin postgres "SELECT oid FROM pg_database WHERE datname='$database_test'")"
source_data_after="$(snapshot "$database_test")"
if [[ "$restored_marker" != "$source_marker" || "$restored_data" != "$source_data" ||
      "$source_oid_after" != "$source_oid" || "$source_data_after" != "$source_data" ]]; then
  echo "Source or restored database differs from the original verification snapshot." >&2
  exit 1
fi
printf 'PASS · restored %s · public tables, owners and rows match · schema=%s · source OID=%s\n' \
  "$restore_database" "$source_marker" "$source_oid"

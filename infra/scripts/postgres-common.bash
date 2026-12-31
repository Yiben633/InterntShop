# Shared by the container's init scripts and checks.
database_dev="${POSTGRES_DB:?Set POSTGRES_DB}"
database_test="${DATABASE_TEST:?Set DATABASE_TEST}"
admin_role="${POSTGRES_USER:?Set POSTGRES_USER}"

for database in "$database_dev" "$database_test"; do
  if [[ ! "$database" =~ ^[a-z][a-z0-9_]{0,62}$ ||
        "$database" =~ ^(postgres|template0|template1)$ ]]; then
    echo "Invalid or reserved database name." >&2
    exit 1
  fi
done
if [[ "$database_dev" == "$database_test" ]]; then
  echo "Development and test database names must differ." >&2
  exit 1
fi

require_roles() {
  app_role="${POSTGRES_APP_USER:?Set POSTGRES_APP_USER}"
  migration_role="${POSTGRES_MIGRATION_USER:?Set POSTGRES_MIGRATION_USER}"
  local role
  for role in "$admin_role" "$app_role" "$migration_role"; do
    if [[ ! "$role" =~ ^[a-z][a-z0-9_]{0,62}$ || "$role" == pg_* || "$role" == public ]]; then
      echo "Invalid or reserved role name." >&2
      exit 1
    fi
  done
  if [[ "$app_role" == postgres || "$migration_role" == postgres ]]; then
    echo "The postgres role cannot be an application or migration role." >&2
    exit 1
  fi
  if [[ "$app_role" == "$migration_role" || "$app_role" == "$admin_role" ||
        "$migration_role" == "$admin_role" ]]; then
    echo "Admin, application, and migration role names must all differ." >&2
    exit 1
  fi
  : "${POSTGRES_APP_PASSWORD:?Set POSTGRES_APP_PASSWORD}"
  : "${POSTGRES_MIGRATION_PASSWORD:?Set POSTGRES_MIGRATION_PASSWORD}"
}

psql_admin() {
  psql -XwAt --set=ON_ERROR_STOP=1 --username "$admin_role" --dbname "$1" --command "$2"
}

# Loopback is trusted by initdb. Use the Compose service address and require SCRAM.
psql_login() {
  PGREQUIREAUTH=scram-sha-256 PGPASSWORD="$2" psql -XwAt --set=ON_ERROR_STOP=1 \
    --set=VERBOSITY=verbose --host=postgres --username "$1" --dbname "$3" --command "$4" || return 1
}

psql_app() {
  psql_login "$app_role" "$POSTGRES_APP_PASSWORD" "$@"
}

psql_migration() {
  psql_login "$migration_role" "$POSTGRES_MIGRATION_PASSWORD" "$@"
}

# The mapping lives on dev so recreating test does not erase it.
require_test_target() {
  local expected
  expected="$(psql_admin "$database_dev" "SELECT current_setting('intentshop.test_database', true)")"
  # Volumes initialized before the mapping used this exact pair.
  if [[ -z "$expected" && "$database_dev" == intentshop_dev && "$database_test" == intentshop_test ]]; then
    return
  fi
  if [[ "$expected" != "$database_test" ]]; then
    echo "Refusing operation: test database does not match the initialized dev/test pair." >&2
    exit 1
  fi
}

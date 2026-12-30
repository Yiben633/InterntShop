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

if [[ "$app_role" == "$migration_role" ||
      "$app_role" == "$admin_role" ||
      "$migration_role" == "$admin_role" ]]; then
  echo "Admin, application, and migration role names must all differ." >&2
  exit 1
fi

psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$admin_role" \
  --dbname "$database_dev" <<'SQL'
\getenv app_role POSTGRES_APP_USER
\getenv app_password POSTGRES_APP_PASSWORD
\getenv migration_role POSTGRES_MIGRATION_USER
\getenv migration_password POSTGRES_MIGRATION_PASSWORD
SELECT format('CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT', :'app_role')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role') \gexec
SELECT format('CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT', :'migration_role')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'migration_role') \gexec
ALTER ROLE :"app_role" WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD :'app_password';
ALTER ROLE :"migration_role" WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD :'migration_password';
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
SQL

for database in "$database_dev" "$database_test"; do
  psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$admin_role" \
    --dbname "$database" --set=database_name="$database" <<'SQL'
\getenv app_role POSTGRES_APP_USER
\getenv migration_role POSTGRES_MIGRATION_USER
REVOKE CONNECT, CREATE, TEMP ON DATABASE :"database_name"
  FROM PUBLIC, :"app_role", :"migration_role";
GRANT CONNECT ON DATABASE :"database_name" TO :"app_role", :"migration_role";
REVOKE ALL ON SCHEMA public FROM PUBLIC, :"app_role", :"migration_role";
GRANT USAGE ON SCHEMA public TO :"app_role";
GRANT USAGE, CREATE ON SCHEMA public TO :"migration_role";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_role" IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_role";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_role" IN SCHEMA public
  GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO :"app_role";
SQL
done

printf 'Configured application and migration roles on %s and %s.\n' \
  "$database_dev" "$database_test"

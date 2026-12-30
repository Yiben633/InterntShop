#!/usr/bin/env bash
set -Eeuo pipefail

source /opt/intentshop-scripts/postgres-common.bash
require_roles
require_test_target

databases=("$database_test")
if [[ "${1:-}" != --test-only ]]; then
  databases=("$database_dev" "$database_test")
fi
if [[ "${1:-}" != --test-only && "${1:-}" != --grants-only ]]; then
  psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$admin_role" \
    --dbname "$database_dev" <<'SQL'
\getenv app_role POSTGRES_APP_USER
\getenv app_password POSTGRES_APP_PASSWORD
\getenv migration_role POSTGRES_MIGRATION_USER
\getenv migration_password POSTGRES_MIGRATION_PASSWORD
BEGIN;
SELECT format('CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT', :'app_role')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_role') \gexec
SELECT format('CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT', :'migration_role')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'migration_role') \gexec
ALTER ROLE :"app_role" WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD :'app_password';
ALTER ROLE :"migration_role" WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD :'migration_password';
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC, :"app_role", :"migration_role";
COMMIT;
SQL
fi

for database in "${databases[@]}"; do
  psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$admin_role" \
    --dbname "$database" --set=database_name="$database" <<'SQL'
\getenv app_role POSTGRES_APP_USER
\getenv migration_role POSTGRES_MIGRATION_USER
BEGIN;
REVOKE CONNECT, CREATE, TEMP ON DATABASE :"database_name"
  FROM PUBLIC, :"app_role", :"migration_role";
GRANT CONNECT ON DATABASE :"database_name" TO :"app_role", :"migration_role";
REVOKE ALL ON SCHEMA public FROM PUBLIC, :"app_role", :"migration_role";
GRANT USAGE ON SCHEMA public TO :"app_role";
GRANT USAGE, CREATE ON SCHEMA public TO :"migration_role";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_role" IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_role";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_role" IN SCHEMA public
  REVOKE SELECT, UPDATE ON SEQUENCES FROM :"app_role";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_role" IN SCHEMA public
  GRANT USAGE ON SEQUENCES TO :"app_role";
COMMIT;
SQL
done

printf 'Configured application and migration roles on %s.\n' "${databases[*]}"

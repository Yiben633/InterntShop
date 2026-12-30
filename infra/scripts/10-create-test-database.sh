#!/usr/bin/env bash
set -Eeuo pipefail

database_dev="${POSTGRES_DB:?POSTGRES_DB must name the development database}"
database_test="${DATABASE_TEST:?DATABASE_TEST must name the test database}"
database_user="${POSTGRES_USER:?POSTGRES_USER must be set}"

if [[ ! "$database_dev" =~ ^[a-z][a-z0-9_]{0,62}$ ||
      ! "$database_test" =~ ^[a-z][a-z0-9_]{0,62}$ ||
      ! "$database_user" =~ ^[a-z][a-z0-9_]{0,62}$ ]]; then
  echo "Database names and role must use lowercase ASCII letters, digits, and underscores." >&2
  exit 1
fi

if [[ "$database_dev" == "$database_test" ]]; then
  echo "Development and test database names must differ." >&2
  exit 1
fi

createdb --username "$database_user" --maintenance-db "$database_dev" \
  --owner "$database_user" "$database_test"

printf 'Created separate development and test databases: %s, %s\n' \
  "$database_dev" "$database_test"

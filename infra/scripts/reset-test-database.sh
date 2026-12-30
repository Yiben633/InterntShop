#!/usr/bin/env bash
set -Eeuo pipefail

database_dev="${POSTGRES_DB:?POSTGRES_DB must name the development database}"
database_test="${DATABASE_TEST:?DATABASE_TEST must name the test database}"
database_user="${POSTGRES_USER:?POSTGRES_USER must be set}"

if [[ "$database_dev" == "$database_test" ]]; then
  echo "Refusing to reset test database because its name matches development." >&2
  exit 1
fi

dropdb --if-exists --force --username "$database_user" \
  --maintenance-db "$database_dev" "$database_test"
createdb --username "$database_user" --maintenance-db "$database_dev" \
  --owner "$database_user" "$database_test"
printf 'PASS · recreated test database %s from empty; %s was not targeted.\n' \
  "$database_test" "$database_dev"

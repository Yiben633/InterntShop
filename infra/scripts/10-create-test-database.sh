#!/usr/bin/env bash
set -Eeuo pipefail

source /opt/intentshop-scripts/postgres-common.bash
require_roles

createdb --username "$admin_role" --maintenance-db "$database_dev" \
  --owner "$admin_role" "$database_test"
psql_admin "$database_dev" \
  "ALTER DATABASE \"$database_dev\" SET intentshop.test_database = '$database_test'"

printf 'Created separate development and test databases: %s, %s\n' \
  "$database_dev" "$database_test"

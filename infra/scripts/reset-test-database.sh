#!/usr/bin/env bash
set -Eeuo pipefail

source /opt/intentshop-scripts/postgres-common.bash
require_roles
require_test_target
# Catch stale credentials before removing the existing test database.
psql_app "$database_dev" "SELECT 1" >/dev/null
psql_migration "$database_dev" "SELECT 1" >/dev/null

dropdb --if-exists --force --username "$admin_role" \
  --maintenance-db "$database_dev" "$database_test"
createdb --username "$admin_role" --maintenance-db "$database_dev" \
  --owner "$admin_role" "$database_test"
bash /opt/intentshop-scripts/20-configure-roles.sh --test-only
printf 'PASS · recreated test database %s from empty; %s was not targeted.\n' \
  "$database_test" "$database_dev"

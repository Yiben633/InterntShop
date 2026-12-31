#!/usr/bin/env bash
set -Eeuo pipefail

source /opt/intentshop-scripts/postgres-common.bash
require_roles

if [[ "$#" != 1 ]]; then
  echo "Usage: seed-identities.sh dev|test" >&2
  exit 2
fi

target="$1"
case "$target" in
  dev)
    database="$database_dev"
    ;;
  test)
    require_test_target
    database="$database_test"
    ;;
  *)
    echo "Expected database target dev or test." >&2
    exit 2
    ;;
esac

sql="$(cat <<'SQL'
BEGIN;

INSERT INTO public.users (email, role)
VALUES
  ('buyer-a@intentshop.invalid', 'buyer'),
  ('buyer-b@intentshop.invalid', 'buyer'),
  ('admin@intentshop.invalid', 'admin')
ON CONFLICT (email_normalized) DO NOTHING;

DO $seed_check$
DECLARE
  valid_count integer;
BEGIN
  SELECT count(*) INTO valid_count
  FROM (VALUES
    ('buyer-a@intentshop.invalid', 'buyer'),
    ('buyer-b@intentshop.invalid', 'buyer'),
    ('admin@intentshop.invalid', 'admin')
  ) AS expected(email_normalized, role)
  JOIN public.users AS actual
    ON actual.email_normalized = expected.email_normalized
   AND actual.role = expected.role;

  IF valid_count <> 3 THEN
    RAISE EXCEPTION 'Identity seed found a role conflict or incomplete fixture.';
  END IF;
END
$seed_check$;

COMMIT;
SQL
)"

psql_app "$database" "$sql"
printf 'PASS · three identity fixtures verified in %s; existing rows were left untouched\n' "$target"

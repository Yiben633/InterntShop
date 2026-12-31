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
    database="$database_test"
    ;;
  *)
    echo "Expected database target dev or test." >&2
    exit 2
    ;;
esac

# Validate both directions before writing. A swapped pair can also redirect dev.
require_test_target

sql="$(cat <<'SQL'
BEGIN;

DO $seed_check$
DECLARE
  fixture record;
BEGIN
  FOR fixture IN SELECT * FROM (VALUES
    ('buyer-a@intentshop.invalid', 'buyer'),
    ('buyer-b@intentshop.invalid', 'buyer'),
    ('admin@intentshop.invalid', 'admin')
  ) AS expected(email, role)
  LOOP
    INSERT INTO public.users (email, role) VALUES (fixture.email, fixture.role)
    ON CONFLICT (email_normalized) DO NOTHING;

    -- Keep each checked identity stable through commit, including existing rows.
    PERFORM 1 FROM public.users
      WHERE email_normalized = fixture.email AND role = fixture.role
      FOR SHARE;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'Identity seed found a role conflict or incomplete fixture.';
    END IF;
  END LOOP;
END;
$seed_check$;

COMMIT;
SQL
)"

psql_app "$database" "$sql"
printf 'PASS · three identity fixtures verified in %s; existing rows were left untouched\n' "$target"

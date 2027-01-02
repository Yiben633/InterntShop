"""Verify the frozen small synthetic catalog without connecting to PostgreSQL."""

from seed_catalog import verify_catalog_snapshot


def main() -> None:
    print(f"PASS · verified catalog snapshot {verify_catalog_snapshot()}")


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        raise SystemExit(str(error)) from None

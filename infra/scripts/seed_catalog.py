"""Load the checked synthetic catalog without overwriting conflicting rows."""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg import Connection

ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = ROOT / "IntentShop-Gemini" / "catalog.csv"
SOURCE_PROVENANCE = "V3 Appendix C"
REQUIRED_FIELDS = {"sku", "name", "category", "price_vnd", "active", "source"}


@dataclass(frozen=True)
class SeedProduct:
    sku: str
    name: str
    category: str
    price_vnd: int
    active: bool


def read_catalog(path: Path = CATALOG_PATH) -> list[SeedProduct]:
    """Validate the complete CSV before a seed transaction can write anything."""
    products: list[SeedProduct] = []
    seen_skus: set[str] = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames is None or not REQUIRED_FIELDS.issubset(reader.fieldnames):
            raise ValueError("Catalog is missing required product or source columns.")
        for line, row in enumerate(reader, start=2):
            sku = row.get("sku") or ""
            name = row.get("name") or ""
            category = row.get("category") or ""
            price = row.get("price_vnd") or ""
            active = row.get("active") or ""
            if not sku or not name.strip() or not category:
                raise ValueError(f"Catalog row {line} has a missing product identity.")
            if sku in seen_skus:
                raise ValueError(f"Catalog repeats SKU {sku}; no rows were seeded.")
            if row.get("source") != "synthetic":
                raise ValueError(f"Catalog row {line} is not labelled synthetic.")
            try:
                price_vnd = int(price)
            except ValueError:
                raise ValueError(f"Catalog row {line} has an invalid VND price.") from None
            if price_vnd < 0 or active not in {"0", "1"}:
                raise ValueError(f"Catalog row {line} has an invalid price or active flag.")
            products.append(
                SeedProduct(
                    sku=sku,
                    name=name,
                    category=category,
                    price_vnd=price_vnd,
                    active=active == "1",
                )
            )
            seen_skus.add(sku)
    if not products:
        raise ValueError("Catalog contains no product rows.")
    return products


def seed_catalog(
    connection: Connection,
    path: Path = CATALOG_PATH,
) -> tuple[int, int]:
    """Insert checked categories and products idempotently, failing on SKU conflicts."""
    products = read_catalog(path)
    categories = sorted({product.category for product in products})
    with connection.transaction():
        category_ids = {}
        for code in categories:
            connection.execute(
                "INSERT INTO categories (code) VALUES (%s) ON CONFLICT (code) DO NOTHING",
                (code,),
            )
            category_id = connection.execute(
                "SELECT id FROM categories WHERE code = %s", (code,)
            ).fetchone()
            if category_id is None:
                raise RuntimeError(f"Category {code} was not available after seed.")
            category_ids[code] = category_id[0]

        for product in products:
            connection.execute(
                "INSERT INTO products "
                "(category_id, sku, name, price_vnd, active, source, is_synthetic) "
                "VALUES (%s, %s, %s, %s, %s, %s, true) "
                "ON CONFLICT (sku) DO NOTHING",
                (
                    category_ids[product.category],
                    product.sku,
                    product.name,
                    product.price_vnd,
                    product.active,
                    SOURCE_PROVENANCE,
                ),
            )
            stored = connection.execute(
                "SELECT categories.code, products.name, products.price_vnd, "
                "products.active, products.source, products.is_synthetic "
                "FROM products JOIN categories ON categories.id = products.category_id "
                "WHERE products.sku = %s",
                (product.sku,),
            ).fetchone()
            expected = (
                product.category,
                product.name,
                product.price_vnd,
                product.active,
                SOURCE_PROVENANCE,
                True,
            )
            if stored != expected:
                raise RuntimeError(
                    f"Existing SKU {product.sku} differs from the checked synthetic seed; "
                    "refusing to overwrite it."
                )
    return len(categories), len(products)


def main() -> None:
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from app.database import load_database_settings, resolve_database_url

    settings = load_database_settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        choices=("dev", "test"),
        default=settings.get("INTENTSHOP_DB_TARGET", "dev").lower(),
        help="database target from infra/.env (default: dev)",
    )
    target = parser.parse_args().target
    settings["INTENTSHOP_DB_TARGET"] = target
    url = resolve_database_url(settings)
    with psycopg.connect(url.render_as_string(hide_password=False)) as connection:
        category_count, product_count = seed_catalog(connection)
    print(
        f"PASS · seeded and verified {product_count} synthetic products "
        f"from {SOURCE_PROVENANCE} in {category_count} categories · target={target}"
    )


if __name__ == "__main__":
    main()

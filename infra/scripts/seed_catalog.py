"""Load the checked synthetic catalog without overwriting conflicting rows."""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg import Connection
from psycopg.types.json import Json

ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = ROOT / "IntentShop-Gemini" / "catalog.csv"
SOURCE_PROVENANCE = "V3 Appendix C"
PORT_TYPES = ("USB-A", "USB-C")
REQUIRED_FIELDS = {
    "sku",
    "name",
    "category",
    "price_vnd",
    "stock",
    "active",
    "ram_gb",
    "ssd_gb",
    "gpu_type",
    "weight_g",
    "vram_gb",
    "ports",
    "requires_port",
    "source",
}


@dataclass(frozen=True)
class SeedProduct:
    sku: str
    name: str
    category: str
    price_vnd: int
    stock: int
    active: bool
    ram_gb: int | None
    ssd_gb: int | None
    gpu_type: str | None
    weight_g: int | None
    vram_gb: int | None
    ports: tuple[str, ...] | None
    requires_port: str | None


def optional_integer(
    row: dict[str, str], field: str, sku: str, *, allow_zero: bool = False
) -> int | None:
    raw = row.get(field) or ""
    if raw == "":
        return None
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"Catalog SKU {sku} has an invalid {field} value.") from None
    if value < 0 or (value == 0 and not allow_zero):
        qualifier = "nonnegative" if allow_zero else "positive"
        raise ValueError(f"Catalog SKU {sku} requires {field} to be {qualifier} or blank.")
    return value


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
            stock = row.get("stock") or ""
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
            try:
                stock_count = int(stock)
            except ValueError:
                raise ValueError(f"Catalog SKU {sku} has an invalid stock value.") from None
            if price_vnd < 0 or stock_count < 0 or active not in {"0", "1"}:
                raise ValueError(f"Catalog row {line} has an invalid price, stock or active flag.")
            if category == "laptop":
                ram_gb = optional_integer(row, "ram_gb", sku)
                ssd_gb = optional_integer(row, "ssd_gb", sku)
                weight_g = optional_integer(row, "weight_g", sku)
                vram_gb = optional_integer(row, "vram_gb", sku, allow_zero=True)
                gpu_type = (row.get("gpu_type") or "").strip() or None
                if gpu_type is not None and gpu_type not in {"integrated", "discrete"}:
                    raise ValueError(f"Catalog SKU {sku} has an unsupported gpu_type.")
                raw_ports = (row.get("ports") or "").strip()
                if raw_ports:
                    supplied_ports = raw_ports.split("+")
                    if (
                        any(port not in PORT_TYPES for port in supplied_ports)
                        or len(supplied_ports) != len(set(supplied_ports))
                    ):
                        raise ValueError(f"Catalog SKU {sku} has invalid laptop ports.")
                    ports = tuple(port for port in PORT_TYPES if port in supplied_ports)
                else:
                    ports = None
                requires_port = (row.get("requires_port") or "").strip() or None
                if requires_port is not None:
                    raise ValueError(f"Laptop SKU {sku} cannot require an accessory port.")
            else:
                spec_values = (
                    row.get("ram_gb"),
                    row.get("ssd_gb"),
                    row.get("gpu_type"),
                    row.get("weight_g"),
                    row.get("vram_gb"),
                )
                if any(value not in {None, ""} for value in spec_values):
                    raise ValueError(f"Non-laptop SKU {sku} cannot have laptop specifications.")
                ram_gb = ssd_gb = gpu_type = weight_g = vram_gb = None
                ports_raw = (row.get("ports") or "").strip()
                if ports_raw:
                    raise ValueError(f"Non-laptop SKU {sku} cannot provide laptop ports.")
                ports = None
                requires_port = (row.get("requires_port") or "").strip() or None
                if requires_port is not None and requires_port not in PORT_TYPES:
                    raise ValueError(f"Accessory SKU {sku} has an unsupported required port.")
            products.append(
                SeedProduct(
                    sku=sku,
                    name=name,
                    category=category,
                    price_vnd=price_vnd,
                    stock=stock_count,
                    active=active == "1",
                    ram_gb=ram_gb,
                    ssd_gb=ssd_gb,
                    gpu_type=gpu_type,
                    weight_g=weight_g,
                    vram_gb=vram_gb,
                    ports=ports,
                    requires_port=requires_port,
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


def seed_laptop_specs(
    connection: Connection,
    path: Path = CATALOG_PATH,
) -> int:
    """Insert checked laptop attributes without changing product sale state."""
    laptops = [product for product in read_catalog(path) if product.category == "laptop"]
    if not laptops:
        raise ValueError("Catalog contains no laptop rows to seed.")

    with connection.transaction():
        for laptop in laptops:
            product_row = connection.execute(
                "SELECT id FROM products WHERE sku = %s", (laptop.sku,)
            ).fetchone()
            if product_row is None:
                raise RuntimeError(
                    f"Laptop SKU {laptop.sku} must exist before its specifications are seeded."
                )
            connection.execute(
                "INSERT INTO laptop_specs "
                "(product_id, ram_gb, ssd_gb, gpu_type, weight_g, vram_gb) "
                "VALUES (%s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (product_id) DO NOTHING",
                (
                    product_row[0],
                    laptop.ram_gb,
                    laptop.ssd_gb,
                    laptop.gpu_type,
                    laptop.weight_g,
                    laptop.vram_gb,
                ),
            )
            stored = connection.execute(
                "SELECT ram_gb, ssd_gb, gpu_type, weight_g, vram_gb "
                "FROM laptop_specs WHERE product_id = %s",
                (product_row[0],),
            ).fetchone()
            expected = (
                laptop.ram_gb,
                laptop.ssd_gb,
                laptop.gpu_type,
                laptop.weight_g,
                laptop.vram_gb,
            )
            if stored != expected:
                raise RuntimeError(
                    f"Existing specifications for SKU {laptop.sku} differ from the checked "
                    "synthetic catalog; refusing to overwrite them."
                )
    return len(laptops)


def seed_connectivity(
    connection: Connection,
    path: Path = CATALOG_PATH,
) -> tuple[int, int]:
    """Load only declared laptop ports and accessory requirements from the catalog."""
    products = read_catalog(path)
    laptops = [product for product in products if product.category == "laptop"]
    accessories = [product for product in products if product.category != "laptop"]
    with connection.transaction():
        for laptop in laptops:
            product_row = connection.execute(
                "SELECT laptop_specs.product_id FROM products "
                "JOIN laptop_specs ON laptop_specs.product_id = products.id "
                "WHERE products.sku = %s",
                (laptop.sku,),
            ).fetchone()
            if product_row is None:
                raise RuntimeError(
                    f"Laptop SKU {laptop.sku} needs a laptop_specs row before ports are seeded."
                )
            ports_json = Json(list(laptop.ports)) if laptop.ports is not None else None
            connection.execute(
                "UPDATE laptop_specs SET ports = %s "
                "WHERE product_id = %s AND ports IS NULL",
                (ports_json, product_row[0]),
            )
            stored = connection.execute(
                "SELECT ports FROM laptop_specs WHERE product_id = %s", (product_row[0],)
            ).fetchone()
            expected_ports = list(laptop.ports) if laptop.ports is not None else None
            if stored is None or stored[0] != expected_ports:
                raise RuntimeError(
                    f"Existing laptop ports for SKU {laptop.sku} differ from the checked "
                    "synthetic catalog; refusing to overwrite them."
                )

        for accessory in accessories:
            connection.execute(
                "UPDATE products SET requires_port = %s "
                "WHERE sku = %s AND requires_port IS NULL",
                (accessory.requires_port, accessory.sku),
            )
            stored = connection.execute(
                "SELECT requires_port FROM products WHERE sku = %s", (accessory.sku,)
            ).fetchone()
            if stored is None or stored[0] != accessory.requires_port:
                raise RuntimeError(
                    f"Existing required port for SKU {accessory.sku} differs from the checked "
                    "synthetic catalog; refusing to overwrite it."
                )
    return len(laptops), len(accessories)


def seed_inventory(
    connection: Connection,
    path: Path = CATALOG_PATH,
) -> int:
    """Insert checked stock balances without changing product sale state."""
    products = read_catalog(path)
    with connection.transaction():
        for product in products:
            product_row = connection.execute(
                "SELECT id FROM products WHERE sku = %s", (product.sku,)
            ).fetchone()
            if product_row is None:
                raise RuntimeError(
                    f"Product SKU {product.sku} must exist before inventory is seeded."
                )
            connection.execute(
                "INSERT INTO inventory (product_id, stock) VALUES (%s, %s) "
                "ON CONFLICT (product_id) DO NOTHING",
                (product_row[0], product.stock),
            )
            stored = connection.execute(
                "SELECT stock FROM inventory WHERE product_id = %s", (product_row[0],)
            ).fetchone()
            if stored is None or stored[0] != product.stock:
                raise RuntimeError(
                    f"Existing inventory for SKU {product.sku} differs from the checked "
                    "synthetic catalog; refusing to overwrite it."
                )
    return len(products)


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
    parser.add_argument(
        "--include-laptop-specs",
        action="store_true",
        help="also seed checked laptop_specs values after product verification",
    )
    parser.add_argument(
        "--include-connectivity",
        action="store_true",
        help="also seed laptop specifications and explicit port data",
    )
    parser.add_argument(
        "--include-inventory",
        action="store_true",
        help="also seed checked product stock balances",
    )
    args = parser.parse_args()
    target = args.target
    settings["INTENTSHOP_DB_TARGET"] = target
    url = resolve_database_url(settings)
    with psycopg.connect(url.render_as_string(hide_password=False)) as connection:
        category_count, product_count = seed_catalog(connection)
        spec_count = (
            seed_laptop_specs(connection)
            if args.include_laptop_specs or args.include_connectivity
            else None
        )
        port_counts = seed_connectivity(connection) if args.include_connectivity else None
        inventory_count = seed_inventory(connection) if args.include_inventory else None
    spec_summary = f" and {spec_count} laptop specs" if spec_count is not None else ""
    port_summary = (
        f" and ports for {port_counts[0]} laptops/{port_counts[1]} accessories"
        if port_counts is not None
        else ""
    )
    inventory_summary = (
        f" and inventory for {inventory_count} products"
        if inventory_count is not None
        else ""
    )
    print(
        f"PASS · seeded and verified {product_count} synthetic products "
        f"from {SOURCE_PROVENANCE} in {category_count} categories{spec_summary}{port_summary}"
        f"{inventory_summary} "
        f"· target={target}"
    )


if __name__ == "__main__":
    main()

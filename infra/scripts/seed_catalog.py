"""Load the checked synthetic catalog without overwriting conflicting rows."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg import Connection
from psycopg.types.json import Json

ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = ROOT / "IntentShop-Gemini" / "catalog.csv"
CATALOG_SNAPSHOT_PATH = ROOT / "IntentShop-Gemini" / "catalog-snapshot.json"
SNAPSHOT_ID = "catalog-small-v1"
# Appendix C v1 stays fixed even if the CSV and its manifest are regenerated together.
SNAPSHOT_SHA256 = "64e245424ac3decfec42e4edd6873ab3dd132d5745ffbd2a0ed44c0de329d310"
SOURCE_PROVENANCE = "V3 Appendix C"
PORT_TYPES = ("USB-A", "USB-C")
CATEGORY_CODES = frozenset({"keyboard", "laptop", "mouse"})
MAX_INT = 2**31 - 1
MAX_BIGINT = 2**63 - 1
OPENING_MOVEMENT_TYPE = "opening"
OPENING_MOVEMENT_REASON = "Opening inventory loaded from checked synthetic catalog."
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
    line_number: int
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


@dataclass(frozen=True)
class CatalogSnapshot:
    snapshot_id: str
    products: tuple[SeedProduct, ...]


def row_error(line_number: int, sku: str, reason: str) -> ValueError:
    item = f" (SKU {sku})" if sku else ""
    return ValueError(f"Catalog row {line_number}{item}: {reason}")


def optional_integer(
    row: dict[str, str],
    field: str,
    line_number: int,
    sku: str,
    *,
    allow_zero: bool = False,
) -> int | None:
    raw = row.get(field) or ""
    if raw == "":
        return None
    unit = "grams" if field == "weight_g" else "GB"
    try:
        value = int(raw)
    except ValueError:
        raise row_error(
            line_number, sku, f"{field} must be a whole-number count of {unit} or blank."
        ) from None
    if value > MAX_INT or "_" in raw or raw != raw.strip():
        raise row_error(
            line_number, sku, f"{field} must be a whole-number count of {unit} or blank."
        )
    if value < 0 or (value == 0 and not allow_zero):
        qualifier = "nonnegative" if allow_zero else "positive"
        raise row_error(
            line_number, sku, f"{field} must be {qualifier} whole {unit} or blank."
        )
    return value


def read_catalog(path: Path = CATALOG_PATH) -> list[SeedProduct]:
    """Validate the complete CSV before a seed transaction can write anything."""
    return _parse_catalog(path.read_bytes())


def _parse_catalog(source: bytes) -> list[SeedProduct]:
    products: list[SeedProduct] = []
    seen_skus: dict[str, int] = {}
    try:
        text = source.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        line = exc.object[:exc.start].count(b"\n") + 1
        raise row_error(line, "", "invalid UTF-8.") from None
    with StringIO(text, newline="") as stream:
        reader = csv.reader(stream, strict=True)
        try:
            header = next(reader, [])
        except csv.Error as exc:
            raise row_error(1, "", f"invalid CSV header ({exc}).") from None
        if not REQUIRED_FIELDS.issubset(header):
            raise row_error(1, "", "missing required product or source columns.")
        if len(set(header)) != len(header):
            raise row_error(1, "", "duplicate columns.")
        while True:
            # Count physical lines, including blanks and newlines in quoted fields.
            line = reader.line_num + 1
            try:
                fields = next(reader, None)
            except csv.Error as exc:
                raise row_error(line, "", f"invalid CSV ({exc}).") from None
            if fields is None:
                break
            if not fields:
                continue
            if len(fields) != len(header):
                raise ValueError(f"Catalog row {line} has the wrong number of columns.")
            row = dict(zip(header, fields, strict=True))
            sku = row.get("sku") or ""
            name = row.get("name") or ""
            category = row.get("category") or ""
            price = row.get("price_vnd") or ""
            stock = row.get("stock") or ""
            active = row.get("active") or ""
            if not sku.strip() or not name.strip() or not category.strip():
                raise row_error(line, sku, "sku, name and category are required.")
            if len(sku) > 64 or sku != sku.strip() or not sku.isprintable():
                raise row_error(line, "", "sku must be unpadded and at most 64 printable characters.")
            if len(name) > 255 or "\x00" in name:
                raise row_error(line, sku, "name must be at most 255 characters without NUL.")
            if sku in seen_skus:
                raise row_error(
                    line,
                    sku,
                    f"duplicate SKU; it first appeared on row {seen_skus[sku]}.",
                )
            if category not in CATEGORY_CODES:
                allowed = ", ".join(sorted(CATEGORY_CODES))
                raise row_error(
                    line, sku, f"unknown category reference {category!r}; expected one of {allowed}."
                )
            if row.get("source") != "synthetic":
                raise row_error(line, sku, "source must be labelled synthetic.")
            try:
                price_vnd = int(price)
            except ValueError:
                raise row_error(line, sku, "price_vnd must be a whole-number amount of VND.") from None
            if (
                price_vnd < 0 or price_vnd > MAX_BIGINT or "_" in price
                or price != price.strip()
            ):
                raise row_error(
                    line, sku, f"price_vnd must be an integer from 0 to {MAX_BIGINT} VND."
                )
            try:
                stock_count = int(stock)
            except ValueError:
                raise row_error(line, sku, "stock must be a whole-number item count.") from None
            if stock_count < 0 or stock_count > MAX_INT or "_" in stock or stock != stock.strip():
                raise row_error(line, sku, f"stock must be an integer from 0 to {MAX_INT} items.")
            if active not in {"0", "1"}:
                raise row_error(line, sku, "active must be 1 (listed) or 0 (hidden).")
            if active == "1" and price_vnd == 0:
                raise row_error(line, sku, "a listed product must have a positive price_vnd in VND.")
            if category == "laptop":
                ram_gb = optional_integer(row, "ram_gb", line, sku)
                ssd_gb = optional_integer(row, "ssd_gb", line, sku)
                weight_g = optional_integer(row, "weight_g", line, sku)
                vram_gb = optional_integer(row, "vram_gb", line, sku, allow_zero=True)
                gpu_type = (row.get("gpu_type") or "").strip() or None
                if gpu_type is not None and gpu_type not in {"integrated", "discrete"}:
                    raise row_error(line, sku, "gpu_type must be integrated, discrete or blank.")
                if gpu_type is not None and vram_gb is not None:
                    if (gpu_type == "integrated") != (vram_gb == 0):
                        raise row_error(
                            line, sku, "gpu_type and vram_gb do not match the declared GPU type."
                        )
                raw_ports = (row.get("ports") or "").strip()
                if raw_ports:
                    supplied_ports = raw_ports.split("+")
                    if (
                        any(port not in PORT_TYPES for port in supplied_ports)
                        or len(supplied_ports) != len(set(supplied_ports))
                    ):
                        raise row_error(
                            line, sku, "ports must list USB-A and/or USB-C once each, separated by '+'."
                        )
                    ports = tuple(port for port in PORT_TYPES if port in supplied_ports)
                else:
                    ports = None
                requires_port = (row.get("requires_port") or "").strip() or None
                if requires_port is not None:
                    raise row_error(line, sku, "a laptop cannot set requires_port.")
            else:
                spec_fields = ("ram_gb", "ssd_gb", "gpu_type", "weight_g", "vram_gb")
                populated_specs = [field for field in spec_fields if row.get(field) not in {None, ""}]
                if populated_specs:
                    raise row_error(
                        line, sku,
                        f"non-laptop category {category!r} cannot provide {populated_specs[0]}.",
                    )
                ram_gb = ssd_gb = gpu_type = weight_g = vram_gb = None
                ports_raw = (row.get("ports") or "").strip()
                if ports_raw:
                    raise row_error(line, sku, "a non-laptop product cannot provide laptop ports.")
                ports = None
                requires_port = (row.get("requires_port") or "").strip() or None
                if requires_port is not None and requires_port not in PORT_TYPES:
                    raise row_error(
                        line, sku, "requires_port must be USB-A, USB-C or blank."
                    )
            products.append(
                SeedProduct(
                    line_number=line,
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
            seen_skus[sku] = line
    if not products:
        raise ValueError("Catalog contains no product rows.")
    return products


def verify_catalog_snapshot(
    path: Path = CATALOG_PATH,
    manifest_path: Path = CATALOG_SNAPSHOT_PATH,
) -> str:
    """Verify the frozen sample file and its named inventory edge cases."""
    return load_catalog_snapshot(path, manifest_path).snapshot_id


def load_catalog_snapshot(
    path: Path = CATALOG_PATH,
    manifest_path: Path = CATALOG_SNAPSHOT_PATH,
) -> CatalogSnapshot:
    """Parse and hash one copy of the CSV, then reuse its values throughout the import."""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Catalog snapshot manifest could not be read.") from None
    if not isinstance(manifest, dict):
        raise ValueError("Catalog snapshot manifest must be a JSON object.")
    snapshot_id = manifest.get("snapshot_id")
    if snapshot_id != SNAPSHOT_ID:
        raise ValueError("Catalog snapshot manifest has an unsupported snapshot_id.")
    if manifest.get("file") != CATALOG_PATH.name or path.name != CATALOG_PATH.name:
        raise ValueError("Catalog snapshot manifest names a different source file.")
    try:
        source = path.read_bytes().replace(b"\r\n", b"\n")
        digest = hashlib.sha256(source).hexdigest()
    except OSError:
        raise ValueError("Catalog snapshot source file could not be read.") from None
    # Report the row and field for malformed input even when the digest changed.
    products = _parse_catalog(source)
    if digest != SNAPSHOT_SHA256 or digest != manifest.get("sha256"):
        raise ValueError(f"Catalog snapshot {snapshot_id} SHA-256 mismatch; refusing to seed.")

    categories: dict[str, int] = {}
    for product in products:
        categories[product.category] = categories.get(product.category, 0) + 1
    if type(manifest.get("sku_count")) is not int or len(products) != manifest["sku_count"]:
        raise ValueError(f"Catalog snapshot {snapshot_id} SKU count does not match its manifest.")
    stock_total = manifest.get("stock_total")
    if type(stock_total) is not int or sum(product.stock for product in products) != stock_total:
        raise ValueError(f"Catalog snapshot {snapshot_id} stock total does not match its manifest.")
    counts = manifest.get("category_counts")
    if not isinstance(counts, dict) or counts != categories or any(
        type(n) is not int for n in counts.values()
    ):
        raise ValueError(f"Catalog snapshot {snapshot_id} category counts do not match its manifest.")

    edge_states = manifest.get("edge_states")
    if not isinstance(edge_states, dict) or set(edge_states) != {"L05", "L07"}:
        raise ValueError(f"Catalog snapshot {snapshot_id} requires L05 and L07 edge states.")
    by_sku = {product.sku: product for product in products}
    for sku, expected in edge_states.items():
        edge = by_sku.get(sku)
        if edge is None or not isinstance(expected, dict):
            raise ValueError(f"Catalog snapshot {snapshot_id} has an invalid edge state for {sku}.")
        if (
            type(expected.get("stock")) is not int
            or expected["stock"] != edge.stock
            or expected.get("active") is not edge.active
        ):
            raise ValueError(f"Catalog snapshot {snapshot_id} edge state for {sku} does not match.")
    return CatalogSnapshot(SNAPSHOT_ID, tuple(products))


def _seed_products(source: Path | CatalogSnapshot) -> tuple[SeedProduct, ...]:
    if isinstance(source, CatalogSnapshot):
        return source.products
    return tuple(read_catalog(source))


def _checked_product_id(connection: Connection, product: SeedProduct) -> UUID:
    """Never attach synthetic details to another product that shares its SKU."""
    stored = connection.execute(
        "SELECT p.id, c.code, p.name, p.price_vnd, p.active, p.source, p.is_synthetic "
        "FROM products p JOIN categories c ON c.id = p.category_id "
        "WHERE p.sku = %s FOR NO KEY UPDATE OF p FOR SHARE OF c",
        (product.sku,),
    ).fetchone()
    if stored is None:
        raise RuntimeError(
            f"Catalog row {product.line_number} (SKU {product.sku}): referenced product "
            "must exist before seeding details."
        )
    expected = (
        product.category, product.name, product.price_vnd, product.active, SOURCE_PROVENANCE, True,
    )
    if stored[1:] != expected:
        raise RuntimeError(
            f"Catalog row {product.line_number}: Existing SKU {product.sku} differs from "
            "the checked synthetic seed; "
            "refusing to overwrite it."
        )
    return stored[0]


def seed_catalog(
    connection: Connection,
    path: Path | CatalogSnapshot = CATALOG_PATH,
) -> tuple[int, int]:
    """Insert checked categories and products idempotently, failing on SKU conflicts."""
    products = _seed_products(path)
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
            _checked_product_id(connection, product)
    return len(categories), len(products)


def seed_laptop_specs(
    connection: Connection,
    path: Path | CatalogSnapshot = CATALOG_PATH,
) -> int:
    """Insert checked laptop attributes without changing product sale state."""
    laptops = [product for product in _seed_products(path) if product.category == "laptop"]
    if not laptops:
        raise ValueError("Catalog contains no laptop rows to seed.")

    with connection.transaction():
        for laptop in laptops:
            product_id = _checked_product_id(connection, laptop)
            connection.execute(
                "INSERT INTO laptop_specs "
                "(product_id, ram_gb, ssd_gb, gpu_type, weight_g, vram_gb) "
                "VALUES (%s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (product_id) DO NOTHING",
                (
                    product_id,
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
                (product_id,),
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
                    f"Catalog row {laptop.line_number}: Existing specifications for SKU "
                    f"{laptop.sku} differ from the checked "
                    "synthetic catalog; refusing to overwrite them."
                )
    return len(laptops)


def seed_connectivity(
    connection: Connection,
    path: Path | CatalogSnapshot = CATALOG_PATH,
) -> tuple[int, int]:
    """Load only declared laptop ports and accessory requirements from the catalog."""
    products = _seed_products(path)
    laptops = [product for product in products if product.category == "laptop"]
    accessories = [product for product in products if product.category != "laptop"]
    with connection.transaction():
        for laptop in laptops:
            product_id = _checked_product_id(connection, laptop)
            ports_json = Json(list(laptop.ports)) if laptop.ports is not None else None
            connection.execute(
                "UPDATE laptop_specs SET ports = %s "
                "WHERE product_id = %s AND ports IS NULL",
                (ports_json, product_id),
            )
            stored = connection.execute(
                "SELECT ports FROM laptop_specs WHERE product_id = %s", (product_id,)
            ).fetchone()
            if stored is None:
                raise RuntimeError(
                    f"Catalog row {laptop.line_number} (SKU {laptop.sku}): "
                    "a laptop_specs row is required before ports are seeded."
                )
            actual_ports = sorted(stored[0]) if stored[0] is not None else None
            expected_ports = sorted(laptop.ports) if laptop.ports is not None else None
            if actual_ports != expected_ports:
                raise RuntimeError(
                    f"Catalog row {laptop.line_number}: Existing laptop ports for SKU "
                    f"{laptop.sku} differ from the checked "
                    "synthetic catalog; refusing to overwrite them."
                )

        for accessory in accessories:
            product_id = _checked_product_id(connection, accessory)
            if accessory.requires_port is not None:
                connection.execute(
                    "UPDATE products SET requires_port = %s, version = version + 1, "
                    "updated_at = statement_timestamp() WHERE id = %s AND requires_port IS NULL",
                    (accessory.requires_port, product_id),
                )
            stored = connection.execute(
                "SELECT requires_port FROM products WHERE id = %s", (product_id,)
            ).fetchone()
            if stored is None or stored[0] != accessory.requires_port:
                raise RuntimeError(
                    f"Catalog row {accessory.line_number}: Existing required port for SKU "
                    f"{accessory.sku} differs from the checked "
                    "synthetic catalog; refusing to overwrite it."
                )
    return len(laptops), len(accessories)


def seed_inventory(
    connection: Connection,
    path: Path | CatalogSnapshot = CATALOG_PATH,
) -> int:
    """Seed balances with one idempotent opening movement for each positive stock."""
    products = _seed_products(path)
    with connection.transaction():
        for product in products:
            product_id = _checked_product_id(connection, product)
            connection.execute(
                "INSERT INTO inventory (product_id, stock) VALUES (%s, %s) "
                "ON CONFLICT (product_id) DO NOTHING",
                (product_id, product.stock),
            )
            stored = connection.execute(
                "SELECT stock FROM inventory WHERE product_id = %s FOR UPDATE",
                (product_id,),
            ).fetchone()
            if stored is None or stored[0] != product.stock:
                raise RuntimeError(
                    f"Catalog row {product.line_number}: Existing inventory for SKU "
                    f"{product.sku} differs from the checked "
                    "synthetic catalog; refusing to overwrite it."
                )

            operation_key = f"opening:catalog-v3:{product.sku}"
            # Only an empty ledger can be backfilled. Offsetting entries also sum to zero.
            if product.stock > 0:
                connection.execute(
                    "INSERT INTO stock_movements "
                    "(product_id, delta, movement_type, reason, operation_key) "
                    "SELECT %s, %s, %s, %s, %s "
                    "WHERE NOT EXISTS (SELECT 1 FROM stock_movements WHERE product_id = %s) "
                    "ON CONFLICT (operation_key) DO NOTHING",
                    (
                        product_id,
                        product.stock,
                        OPENING_MOVEMENT_TYPE,
                        OPENING_MOVEMENT_REASON,
                        operation_key,
                        product_id,
                    ),
                )
            opening = connection.execute(
                "SELECT product_id, order_item_id, delta, movement_type, reason "
                "FROM stock_movements WHERE operation_key = %s",
                (operation_key,),
            ).fetchone()
            ledger = connection.execute(
                "SELECT count(*) FILTER (WHERE movement_type = %s), coalesce(sum(delta), 0) "
                "FROM stock_movements WHERE product_id = %s",
                (OPENING_MOVEMENT_TYPE, product_id),
            ).fetchone()
            if ledger is None:
                raise RuntimeError("The stock movement summary query did not return a row.")
            expected_opening = None
            if product.stock > 0:
                expected_opening = (
                    product_id, None, product.stock, OPENING_MOVEMENT_TYPE, OPENING_MOVEMENT_REASON,
                )
            if opening != expected_opening or ledger[0] != int(product.stock > 0):
                raise RuntimeError(
                    f"Catalog row {product.line_number}: SKU {product.sku} has a missing, "
                    "unexpected or conflicting opening movement."
                )
            if ledger[1] != stored[0]:
                raise RuntimeError(
                    f"Catalog row {product.line_number}: inventory for SKU {product.sku} "
                    "does not reconcile with its movement ledger."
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
    snapshot = load_catalog_snapshot()
    # psycopg accepts a libpq URI, without SQLAlchemy's +psycopg driver suffix.
    url = resolve_database_url(settings).set(drivername="postgresql")
    with (
        psycopg.connect(url.render_as_string(hide_password=False)) as connection,
        connection.transaction(),
    ):
        category_count, product_count = seed_catalog(connection, snapshot)
        spec_count = (
            seed_laptop_specs(connection, snapshot)
            if args.include_laptop_specs or args.include_connectivity
            else None
        )
        port_counts = seed_connectivity(connection, snapshot) if args.include_connectivity else None
        inventory_count = seed_inventory(connection, snapshot) if args.include_inventory else None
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
        f"{inventory_summary} · snapshot={snapshot.snapshot_id} "
        f"· target={target}"
    )


if __name__ == "__main__":
    try:
        main()
    except psycopg.Error as exc:
        # Connection errors can echo the DSN. Never include it in CLI output.
        raise SystemExit(f"Catalog seed failed ({exc.sqlstate or type(exc).__name__}).") from None
    except (ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from None

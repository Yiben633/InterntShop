"""Offline checks for malformed specs, connectivity and stock in the sample CSV."""

import csv
import tempfile
import unittest
from pathlib import Path

from infra.scripts.seed_catalog import (
    CATALOG_PATH,
    CATALOG_SNAPSHOT_PATH,
    read_catalog,
    verify_catalog_snapshot,
)


class CatalogInputTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "fixture.csv"
        with CATALOG_PATH.open(encoding="utf-8-sig", newline="") as stream:
            self.header, *self.rows = csv.reader(stream)

    def write(self, *rows):
        with self.path.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows([self.header, *rows])

    def test_misaligned_rows_and_duplicate_stock_column(self):
        row = self.rows[0]
        for malformed in (row + ["extra"], row[:-1]):
            self.write(malformed)
            with self.assertRaisesRegex(ValueError, "row 2"):
                read_catalog(self.path)
        self.header.append("stock")
        self.write(row + ["100"])
        with self.assertRaisesRegex(ValueError, "duplicate columns"):
            read_catalog(self.path)

    def test_invalid_numbers_inconsistent_gpu_and_repeated_ports(self):
        for sku, field, value in (
            ("L01", "vram_gb", "2"), ("L02", "vram_gb", "0"),
            ("L01", "ports", "USB-A+USB-A"), ("L02", "ports", "USB-D"),
            ("A01", "ram_gb", "16"), ("L01", "requires_port", "USB-C"),
            ("L08", "weight_g", "0"), ("L02", "ssd_gb", "2147483648"),
            ("L02", "stock", "2147483648"), ("L02", "stock", "1_0"),
            ("L02", "stock", "1.5"), ("L02", "stock", ""),
        ):
            with self.subTest(sku=sku, field=field, value=value):
                row = next(r.copy() for r in self.rows if r[0] == sku)
                row[self.header.index(field)] = value
                self.write(row)
                with self.assertRaises(ValueError):
                    read_catalog(self.path)

    def test_invalid_units_and_category_reference_report_row_and_reason(self):
        cases = (
            ("price_vnd", "19490.5", "price_vnd must be a whole-number amount of VND"),
            ("weight_g", "1.42", "weight_g must be a whole-number count of grams"),
            ("stock", "1.5", "stock must be a whole-number item count"),
            ("category", "laptpo", "unknown category reference 'laptpo'"),
        )
        for field, value, reason in cases:
            with self.subTest(field=field, value=value):
                row = next(r.copy() for r in self.rows if r[0] == "L02")
                row[self.header.index(field)] = value
                self.write(self.rows[0], row)
                with self.assertRaisesRegex(
                    ValueError, rf"Catalog row 3 \(SKU L02\): .*{reason}"
                ):
                    read_catalog(self.path)

    def test_duplicate_sku_reports_duplicate_and_first_rows(self):
        first, second = self.rows[:2]
        duplicate = second.copy()
        duplicate[0] = first[0]
        self.write(first, duplicate)
        with self.assertRaisesRegex(
            ValueError,
            r"Catalog row 3 \(SKU L01\): duplicate SKU; it first appeared on row 2",
        ):
            read_catalog(self.path)

    def test_missing_values_are_distinct_from_known_zero(self):
        row = next(r for r in self.rows if r[0] == "L02")
        row[self.header.index("vram_gb")] = ""
        row[self.header.index("ports")] = ""
        self.write(*reversed(self.rows))
        products = {p.sku: p for p in read_catalog(self.path)}
        self.assertEqual(sum(p.stock for p in products.values()), 29)
        self.assertIsNone(products["L02"].vram_gb)
        self.assertIsNone(products["L02"].ports)
        self.assertIsNone(products["L08"].weight_g)
        self.assertEqual(products["L08"].vram_gb, 0)
        self.assertEqual(products["A04"].stock, 0)


class CatalogSnapshotTests(unittest.TestCase):
    def test_checked_snapshot_matches_frozen_inventory_edge_states(self):
        self.assertEqual(verify_catalog_snapshot(), "catalog-small-v1")

    def test_windows_line_endings_keep_the_same_snapshot_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.csv"
            source = CATALOG_PATH.read_bytes()
            path.write_bytes(source.replace(b"\n", b"\r\n"))
            self.assertEqual(
                verify_catalog_snapshot(path, CATALOG_SNAPSHOT_PATH), "catalog-small-v1"
            )

    def test_changed_csv_is_rejected_before_it_can_be_seeded(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.csv"
            content = CATALOG_PATH.read_text(encoding="utf-8-sig")
            path.write_text(content.replace("L05", "L05X", 1), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                verify_catalog_snapshot(path, CATALOG_SNAPSHOT_PATH)

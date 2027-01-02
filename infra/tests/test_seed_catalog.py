"""Offline checks for malformed specs, connectivity and stock in the sample CSV."""

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from infra.scripts.seed_catalog import (
    CATALOG_PATH,
    CATALOG_SNAPSHOT_PATH,
    load_catalog_snapshot,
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

    def test_physical_line_numbers_after_blank_and_multiline_records(self):
        self.rows[0][1] = "First line\nSecond line"
        self.rows[1][self.header.index("weight_g")] = "1.42"
        self.write(self.rows[0], [], self.rows[1])
        with self.assertRaisesRegex(ValueError, r"Catalog row 5 \(SKU L02\): weight_g"):
            read_catalog(self.path)

    def test_invalid_product_keys_and_text_report_the_offending_row(self):
        for field, value in (
            ("sku", "L01 "), ("sku", "x" * 65), ("name", "x" * 256), ("name", "a\x00b")
        ):
            with self.subTest(field=field, value=value):
                invalid = self.rows[1].copy()
                invalid[self.header.index(field)] = value
                self.write(self.rows[0], invalid)
                with self.assertRaisesRegex(ValueError, rf"Catalog row 3(?: \(SKU L02\))?: {field}"):
                    read_catalog(self.path)

    def test_rejects_unterminated_csv_field_with_line_number(self):
        self.write(self.rows[0])
        text = self.path.read_text(encoding="utf-8").rstrip().replace(',synthetic', ',"synthetic')
        self.path.write_text(text, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Catalog row 2.*CSV"):
            read_catalog(self.path)


class CatalogSnapshotTests(unittest.TestCase):
    def test_checked_snapshot_matches_frozen_inventory_edge_states(self):
        self.assertEqual(verify_catalog_snapshot(), "catalog-small-v1")

    def test_windows_line_endings_keep_the_same_snapshot_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.csv"
            source = CATALOG_PATH.read_bytes().replace(b"\r\n", b"\n")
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

    def test_replacing_csv_and_digest_cannot_reuse_the_frozen_id(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.csv"
            manifest_path = path.with_name("catalog-snapshot.json")
            data = CATALOG_PATH.read_bytes().replace(b"\r\n", b"\n")
            changed = data.replace(b"19490000", b"19500000")
            self.assertNotEqual(changed, data)
            path.write_bytes(changed)
            manifest = json.loads(CATALOG_SNAPSHOT_PATH.read_text(encoding="utf-8"))
            manifest["sha256"] = hashlib.sha256(changed).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                verify_catalog_snapshot(path, manifest_path)

    def test_snapshot_parses_the_bytes_that_were_hashed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.csv"
            original = CATALOG_PATH.read_bytes()
            path.write_bytes(original)

            def replace_after_read():
                path.write_bytes(original.replace(b"19490000", b"19500000"))
                return original

            with patch.object(Path, "read_bytes", side_effect=replace_after_read) as read:
                snapshot = load_catalog_snapshot(path)
            read.assert_called_once()
            prices = {p.sku: p.price_vnd for p in snapshot.products}
            self.assertEqual(prices["L02"], 19490000)
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                load_catalog_snapshot(path)

    def test_invalid_snapshot_reports_field_before_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.csv"
            path.write_bytes(CATALOG_PATH.read_bytes().replace(b",2150,", b",2.15,"))
            with self.assertRaisesRegex(ValueError, r"Catalog row 3 \(SKU L02\): weight_g"):
                verify_catalog_snapshot(path)

    def test_manifest_rejects_invalid_metadata_including_boolean_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            original = json.loads(CATALOG_SNAPSHOT_PATH.read_text(encoding="utf-8"))
            for field, value in (
                ("snapshot_id", "catalog-small-v2"),
                ("file", "other.csv"),
                ("sku_count", 12.0),
                ("stock_total", 30),
                ("category_counts", {**original["category_counts"], "keyboard": True}),
                ("edge_states", {"L05": {"stock": 0, "active": True}}),
                ("edge_states", {**original["edge_states"], "L05": {"stock": False, "active": True}}),
                ("edge_states", {**original["edge_states"], "L07": {"stock": 2, "active": True}}),
            ):
                with self.subTest(field=field, value=value):
                    path.write_text(json.dumps({**original, field: value}), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        verify_catalog_snapshot(manifest_path=path)

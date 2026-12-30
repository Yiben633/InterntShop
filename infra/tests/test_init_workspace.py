"""Offline safety and repeatability checks for init_workspace.py."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

from init_workspace import DIRECTORIES, ensure_structure


class EnsureStructureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_creates_missing_folders_and_git_markers(self):
        result = ensure_structure(self.root)

        self.assertEqual(result, [("created", name) for name in DIRECTORIES])
        for name in DIRECTORIES:
            target = self.root / name
            self.assertTrue(target.is_dir())
            self.assertTrue((target / ".gitkeep").is_file())
            self.assertEqual((target / ".gitkeep").read_bytes(), b"")

    def test_existing_directory_and_contents_are_untouched(self):
        docs = self.root / "docs"
        docs.mkdir()
        sentinel = docs / "keep.txt"
        sentinel.write_bytes(b"existing user content\n")
        before = sentinel.stat()

        result = ensure_structure(self.root)

        self.assertEqual(
            result,
            [("created", "apps"), ("created", "contracts"),
             ("created", "data"), ("existing", "docs")],
        )
        after = sentinel.stat()
        self.assertEqual(sentinel.read_bytes(), b"existing user content\n")
        self.assertEqual(after.st_mtime_ns, before.st_mtime_ns)
        self.assertFalse((docs / ".gitkeep").exists())

    def test_second_run_is_idempotent(self):
        ensure_structure(self.root)
        markers = {
            name: ((self.root / name / ".gitkeep").read_bytes(),
                   (self.root / name / ".gitkeep").stat().st_mtime_ns)
            for name in DIRECTORIES
        }

        result = ensure_structure(self.root)

        self.assertEqual(result, [("existing", name) for name in DIRECTORIES])
        for name in DIRECTORIES:
            marker = self.root / name / ".gitkeep"
            self.assertEqual(marker.read_bytes(), markers[name][0])
            self.assertEqual(marker.stat().st_mtime_ns, markers[name][1])

    def test_conflict_aborts_before_creating_other_folders(self):
        (self.root / "contracts").write_text("preserve me", encoding="utf-8")

        with self.assertRaisesRegex(FileExistsError, "contracts/ exists"):
            ensure_structure(self.root)

        self.assertFalse((self.root / "apps").exists())
        self.assertEqual(
            (self.root / "contracts").read_text(encoding="utf-8"), "preserve me"
        )

    def test_directory_link_is_rejected_before_writing(self):
        other = self.root / "other"
        other.mkdir()
        link = self.root / "docs"
        if os.name == "nt":
            subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                            "New-Item -ItemType Junction -Path docs -Target other -ErrorAction Stop"],
                           cwd=self.root, capture_output=True, check=True)
        else:
            link.symlink_to(other, target_is_directory=True)
        with self.assertRaisesRegex(FileExistsError, "docs/ is a link"):
            ensure_structure(self.root)
        self.assertFalse((self.root / "apps").exists())
        self.assertEqual(list(other.iterdir()), [])

    def test_write_failure_rolls_back_only_own_empty_markers(self):
        original_open = Path.open

        def fail_on_data(path, *args, **kwargs):
            if path.parent.name == "data":
                (self.root / "apps" / ".gitkeep").write_bytes(b"added during init")
                raise PermissionError("simulated write failure")
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", fail_on_data), self.assertRaises(PermissionError):
            ensure_structure(self.root)
        self.assertEqual((self.root / "apps" / ".gitkeep").read_bytes(), b"added during init")
        self.assertEqual(list(self.root.iterdir()), [self.root / "apps"])


if __name__ == "__main__":
    unittest.main()

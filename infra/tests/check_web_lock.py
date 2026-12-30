"""Exercise npm ci and the TypeScript compiler outside the working tree."""

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "apps/web"
WORKSPACE = WEB.parents[1]
NPM = shutil.which("npm")


class WebLockReview(unittest.TestCase):
    def test_clean_install_typecheck_and_drift(self):
        self.assertIsNotNone(NPM, "Install npm to run this check")
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder)
            root = workspace / "apps" / "web"
            root.mkdir(parents=True)
            contract_dir = workspace / "IntentShop-Gemini"
            contract_dir.mkdir()
            shutil.copyfile(WORKSPACE / "IntentShop-Gemini/openapi.json", contract_dir / "openapi.json")
            for name in ("package.json", "package-lock.json", "tsconfig.json"):
                shutil.copyfile(WEB / name, root / name)
            shutil.copyfile(WEB / "next-env.d.ts", root / "next-env.d.ts")
            shutil.copytree(WEB / "app", root / "app")
            shutil.copytree(WEB / "components", root / "components")
            shutil.copytree(WEB / "lib", root / "lib")
            shutil.copytree(WEB / "scripts", root / "scripts")
            shutil.copytree(WEB / "tests", root / "tests")
            lock = root / "package-lock.json"
            before = lock.read_bytes()

            def npm(*args, error=None):
                result = subprocess.run([NPM, *args], cwd=root, timeout=120, check=False,
                                        capture_output=True, encoding="utf-8", errors="replace")
                if error:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertTrue(error in result.stdout + result.stderr, f"Expected {error}")
                else:
                    self.assertEqual(result.returncode, 0, (result.stdout + result.stderr)[-1000:])
                self.assertTrue(before == lock.read_bytes(), "Lockfile changed")

            install = ("ci", "--include=dev", "--ignore-scripts", "--no-audit", "--no-fund")
            for _ in range(2):
                npm(*install)
                npm("ls", "--all")
                npm("run", "typecheck")
                npm("test")
            print("SHA-256", hashlib.sha256(before).hexdigest())
            (root / "invalid.ts").write_text("const numberOnly: number = 'invalid';", encoding="utf-8")
            npm("run", "typecheck", error="TS2322")
            manifest = root / "package.json"
            changed = json.loads(manifest.read_text(encoding="utf-8"))
            changed["devDependencies"]["typescript"] = "5.9.2"
            manifest.write_text(json.dumps(changed), encoding="utf-8")
            npm(*install, error="Invalid: lock file")


if __name__ == "__main__":
    unittest.main(verbosity=2)

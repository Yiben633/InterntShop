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
            for name in ("package.json", "package-lock.json", "tsconfig.json", "biome.json"):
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
                # Reinstalling Next on Windows can spend over two minutes replacing node_modules.
                timeout = 300 if args[0] == "ci" else 120
                result = subprocess.run([NPM, *args], cwd=root, timeout=timeout, check=False,
                                        capture_output=True, encoding="utf-8", errors="replace")
                if error:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertTrue(error in result.stdout + result.stderr, f"Expected {error}")
                else:
                    self.assertEqual(result.returncode, 0, (result.stdout + result.stderr)[-1000:])
                self.assertTrue(before == lock.read_bytes(), "Lockfile changed")

            install = ("ci", "--include=dev", "--ignore-scripts", "--no-audit", "--no-fund", "--prefer-offline")
            for attempt in (1, 2):
                print(f"npm ci {attempt}/2", flush=True)
                npm(*install)
                npm("ls", "--all")
                npm("run", "lint")
                npm("run", "typecheck")
                npm("test")
            print("SHA-256", hashlib.sha256(before).hexdigest(), flush=True)
            lint_probe = root / "qa-negative-probe.ts"
            lint_probe.write_text("const unused: number = 1;\n", encoding="utf-8")
            npm("run", "lint", error="noUnusedVariables")
            lint_probe.unlink()
            test_probe = root / "tests" / "qa-negative.test.mjs"
            test_probe.write_text(
                'import assert from "node:assert/strict";\n'
                'import { test } from "node:test";\n'
                'test("intentional failure probe", () => assert.equal(1, 2));\n',
                encoding="utf-8",
            )
            npm("test", error="intentional failure probe")
            test_probe.unlink()
            types = root / "lib/api.generated.ts"
            original = types.read_text(encoding="utf-8")
            types.write_text(original, encoding="utf-8", newline="\r\n")
            npm("run", "check:api-types")
            types.write_text(original + "// drift\n", encoding="utf-8")
            npm("run", "check:api-types", error="npm run generate:api-types")
            npm("run", "generate:api-types")
            self.assertEqual(types.read_text(encoding="utf-8"), original)
            (root / "invalid.ts").write_text("const numberOnly: number = 'invalid';", encoding="utf-8")
            npm("run", "typecheck", error="TS2322")
            manifest = root / "package.json"
            changed = json.loads(manifest.read_text(encoding="utf-8"))
            changed["devDependencies"]["typescript"] = "5.9.2"
            manifest.write_text(json.dumps(changed), encoding="utf-8")
            npm(*install, error="Invalid: lock file")


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Workspace environment sample and secret-output checks."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from check_fresh_install import clean_environment, copy_clean_sources, source_paths

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = {
    "INTENTSHOP_AI_MODE": "gemini",
    "GEMINI_API_KEY": "",
    "GEMINI_INTENT_MODEL": "gemini-3.1-flash-lite",
    "GEMINI_EMBEDDING_MODEL": "gemini-embedding-2",
}


def validate_sample(content):
    seen = set()
    for number, line in enumerate(content.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name, sep, value = stripped.partition("=")
        if not sep or name in seen or name not in EXPECTED or value != EXPECTED[name]:
            raise ValueError(f"Invalid sample assignment at line {number}")
        seen.add(name)
    if seen != EXPECTED.keys():
        raise ValueError("Missing sample assignment")


class WorkspaceConfigTests(unittest.TestCase):
    def test_clean_copy_uses_git_filtered_index_instead_of_checkout_eol(self):
        relative = Path("apps/web/tsconfig.json")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / relative
            source.parent.mkdir(parents=True)
            source.write_bytes(b"checkout\r\n")
            with patch("check_fresh_install.ROOT", root), patch(
                "check_fresh_install.source_paths", return_value=[relative]
            ), patch("check_fresh_install.subprocess.run") as run:
                run.return_value.stdout = b"index\n"
                self.assertEqual(copy_clean_sources(root / "clean"), 1)
                self.assertEqual((root / "clean" / relative).read_bytes(), b"index\n")
                self.assertEqual(
                    run.call_args.args[0],
                    ["git", "cat-file", "--filters", "--path=apps/web/tsconfig.json",
                     ":apps/web/tsconfig.json"],
                )

    def test_git_checkout_keeps_source_files_lf_on_windows(self):
        for path in ("apps/web/tsconfig.json", "apps/web/lib/api-client.ts",
                     "IntentShop-Gemini/check.py", "docs/qa/S02/REVIEW-PHASE-02.md"):
            with self.subTest(path=path):
                result = subprocess.run(["git", "check-attr", "eol", "--", path],
                                        cwd=ROOT, capture_output=True, text=True, check=True)
                self.assertTrue(result.stdout.rstrip().endswith(": lf"), result.stdout)
        result = subprocess.run(["git", "check-attr", "eol", "--", "IntentShop-Gemini/START-GEMINI.cmd"],
                                cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertTrue(result.stdout.rstrip().endswith(": crlf"), result.stdout)

    def test_alembic_cli_uses_process_port_and_honors_disabled_dotenv(self):
        project = ROOT / "IntentShop-Gemini"
        config = (project / "alembic.ini").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            (workspace / "infra").mkdir()
            (workspace / "demo").mkdir()
            (workspace / "infra/.env").write_text(
                (ROOT / "infra/.env.example").read_text(encoding="utf-8"), encoding="utf-8-sig"
            )
            ini = workspace / "demo/alembic.ini"
            ini.write_text(config.replace("%(here)s", project.as_posix()), encoding="utf-8")
            env = clean_environment()
            env["POSTGRES_PORT"] = "55888"
            command = [sys.executable, "-B", "-m", "alembic", "-c", str(ini),
                       "-x", "target=test", "upgrade", "head", "--sql"]

            def offline():
                return subprocess.run(command, cwd=project, env=env, capture_output=True, timeout=30)

            disabled = offline()
            self.assertNotEqual(disabled.returncode, 0)
            self.assertIn(b"DATABASE_MIGRATION_URL_TEST is missing", disabled.stderr)
            del env["PYTHON_DOTENV_DISABLED"]
            enabled = offline()
            self.assertEqual(enabled.returncode, 0, "Alembic ignored the process port or failed to load")
            self.assertIn(b"db003_baseline", enabled.stdout)

    def test_fresh_install_filters_local_database_and_interpreter_settings(self):
        settings = dict.fromkeys((
            "DATABASE_MIGRATION_URL_TEST", "DATABASE_MIGRATION_URL_DEV", "DATABASE_URL_DEV",
            "POSTGRES_PASSWORD", "GEMINI_API_KEY", "INTENTSHOP_AI_MODE", "PYTHONPATH",
            "PYTHONHOME", "VIRTUAL_ENV", "INTENTSHOP_DEMO_PORT", "INTENTSHOP_API_BASE_URL",
        ), "fixture")
        env = clean_environment(settings)
        self.assertFalse(settings.keys() & env.keys())
        self.assertEqual(env["PYTHON_DOTENV_DISABLED"], "1")
        self.assertEqual(env["NEXT_PUBLIC_API_BASE_URL"], "")

    def test_clean_copy_counts_each_tracked_file_once(self):
        listing = b"infra/tests/check_fresh_install.py\0infra/README.md\0"
        with patch("check_fresh_install.subprocess.run") as run:
            run.return_value.stdout = listing
            self.assertEqual(source_paths(), [Path("infra/tests/check_fresh_install.py"), Path("infra/README.md")])

    def test_sample_has_expected_variables_and_no_api_key(self):
        for path in (".env.example", "IntentShop-Gemini/.env.example"):
            with self.subTest(path=path):
                validate_sample((ROOT / path).read_text(encoding="utf-8"))

    def test_bad_sample_fails_without_echoing_assignments(self):
        good = "\n".join(f"{key}={value}" for key, value in EXPECTED.items())
        fake = "OPS002_PRIVATE_FIXTURE"
        for bad in (good.replace("GEMINI_API_KEY=", f"GEMINI_API_KEY={fake}"),
                    f"GEMINI_API_KEY={fake}\n{good}", good + "\nGEMINI_API_KEY=",
                    good + "\n" + fake, good.split("\n", 1)[1]):
            with self.assertRaises(ValueError) as error:
                validate_sample(bad)
            self.assertFalse(fake in str(error.exception))

    def test_git_ignores_local_env_and_venv_but_keeps_example(self):
        for prefix in ("", "IntentShop-Gemini/", "infra/", "apps/web/"):
            for name in (".env", ".env.local", ".venv/probe", ".env.example"):
                path = prefix + name
                ignored = subprocess.run(["git", "check-ignore", "--no-index", "-q", "--", path],
                                         cwd=ROOT, check=False)
                self.assertEqual(ignored.returncode, int(name == ".env.example"), path)
        tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).split(b"\0")
        for path in tracked:
            parts = path.lower().split(b"/")
            self.assertFalse(b".venv" in parts or parts[-1] == b".env" or
                             (parts[-1].startswith(b".env.") and parts[-1] != b".env.example"),
                             "Local configuration or venv found in Git index")

    def test_root_environment_check_does_not_echo_key(self):
        sentinel = "OPS002_FAKE_KEY_OUTPUT_SENTINEL"
        environment = os.environ.copy()
        environment["GEMINI_API_KEY"] = sentinel
        result = subprocess.run(
            [sys.executable, "-B", "IntentShop-Gemini/check.py"],
            cwd=ROOT,
            env=environment,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

        self.assertEqual(result.returncode, 0, "Root environment check must pass")
        self.assertFalse(sentinel in result.stdout + result.stderr, "Checker exposed test key")


if __name__ == "__main__":
    unittest.main()

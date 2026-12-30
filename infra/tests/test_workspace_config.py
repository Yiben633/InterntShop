"""Workspace environment sample and secret-output checks."""

from pathlib import Path
import os
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]
EXPECTED_KEYS = {
    "INTENTSHOP_AI_MODE",
    "GEMINI_API_KEY",
    "GEMINI_INTENT_MODEL",
    "GEMINI_EMBEDDING_MODEL",
}


def read_sample():
    values = {}
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name, value = stripped.split("=", 1)
        values[name.strip()] = value.strip()
    return values


class WorkspaceConfigTests(unittest.TestCase):
    def test_sample_has_expected_variables_and_no_api_key(self):
        values = read_sample()

        self.assertEqual(set(values), EXPECTED_KEYS, "Sample variable names do not match")
        self.assertEqual(values["GEMINI_API_KEY"], "", "Sample API key must be blank")
        self.assertTrue(
            values["INTENTSHOP_AI_MODE"] == "gemini"
            and values["GEMINI_INTENT_MODEL"] == "gemini-3.1-flash-lite"
            and values["GEMINI_EMBEDDING_MODEL"] == "gemini-embedding-2",
            "Non-secret sample defaults do not match the current demo",
        )

    def test_git_ignores_local_env_and_venv_but_keeps_example(self):
        for path in (".env", ".venv/ops002-probe"):
            ignored = subprocess.run(
                ["git", "check-ignore", "--no-index", "-q", path],
                cwd=ROOT,
                check=False,
            )
            self.assertEqual(ignored.returncode, 0, "Git must ignore local config paths")

        sample = subprocess.run(
            ["git", "check-ignore", "--no-index", "-q", ".env.example"],
            cwd=ROOT,
            check=False,
        )
        self.assertEqual(sample.returncode, 1, "Git must keep .env.example trackable")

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
        self.assertNotIn(sentinel, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

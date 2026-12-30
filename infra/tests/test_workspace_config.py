"""Workspace environment sample and secret-output checks."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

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

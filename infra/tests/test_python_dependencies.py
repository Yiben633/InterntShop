"""Basic integrity checks for the fully pinned Python requirements file."""

import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS = ROOT / "IntentShop-Gemini" / "requirements.txt"
DEV_REQUIREMENTS = ROOT / "IntentShop-Gemini" / "requirements-dev.txt"


class PythonRequirementsTests(unittest.TestCase):
    def test_all_installed_packages_are_exactly_pinned(self):
        entries = [
            line.strip()
            for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]

        pins = {}
        for entry in entries:
            match = re.fullmatch(r"([\w.-]+)(?:\[binary\])?==(\d+(?:\.\d+)+)", entry)
            self.assertIsNotNone(match, "Expected one exact release per line")
            name = re.sub(r"[-_.]+", "-", match[1].lower())
            self.assertNotIn(name, pins, "Duplicate distribution")
            pins[name] = match[2]
        self.assertTrue({"httpx", "python-dotenv", "pydantic", "fastapi", "uvicorn",
                         "sqlalchemy", "alembic", "psycopg", "psycopg-binary"} <= pins.keys())
        self.assertEqual(pins["psycopg"], pins["psycopg-binary"])

    def test_development_tools_are_pinned_separately(self):
        entries = DEV_REQUIREMENTS.read_text(encoding="utf-8").splitlines()
        self.assertIn("-r requirements.txt", entries)
        self.assertIn("ruff==0.17.8", entries)
        self.assertIn("mypy==2.5.0", entries)
        self.assertIn("PyYAML==6.0.3", entries)

    def test_offline_runner_rejects_dns_tcp_udp_before_import(self):
        # Exercise the audit hook in a child process without sending any packets.
        probe = """
import os, socket, sys
from run_offline_api import prepare_offline
prepare_offline()
if (os.environ.get("GEMINI_API_KEY") != "" or os.getenv("INTENTSHOP_AI_MODE") != "local"
        or os.getenv("PYTHON_DOTENV_DISABLED") != "1" or "GEMINI_INTENT_MODEL" in os.environ):
    raise SystemExit("Inherited local settings")
left, right = socket.socketpair()
left.close()
right.close()
for family, kind in [(socket.AF_INET, socket.SOCK_STREAM), (socket.AF_INET6, socket.SOCK_DGRAM)]:
    try:
        socket.socket(family, kind).close()
    except AssertionError:
        continue
    raise SystemExit("Allowed an Internet socket")
for event, args in [
    ("socket.connect", (None, ("192.0.2.1", 443))),
    ("socket.sendto", (None, ("2001:db8::1", 53))),
    ("socket.sendmsg", (None, ("192.0.2.1", 53))),
    ("socket.getaddrinfo", ("example.invalid", 443, 0, 0, 0)),
    ("socket.gethostbyname", ("example.invalid",)),
    ("socket.gethostbyaddr", ("192.0.2.1",)),
    ("socket.getnameinfo", (("192.0.2.1", 1),)),
]:
    try:
        sys.audit(event, *args)
    except AssertionError:
        continue
    raise SystemExit("Allowed " + event)
"""
        subprocess.run([sys.executable, "-B", "-c", probe], cwd=Path(__file__).parent,
                       env=dict(os.environ, GEMINI_API_KEY="dummy", INTENTSHOP_AI_MODE="gemini",
                                GEMINI_INTENT_MODEL="dummy"), check=True)


if __name__ == "__main__":
    unittest.main()

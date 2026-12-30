"""Basic integrity checks for the fully pinned Python requirements file."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS = ROOT / "IntentShop-Gemini" / "requirements.txt"


class PythonRequirementsTests(unittest.TestCase):
    def test_all_installed_packages_are_exactly_pinned(self):
        entries = [
            line.strip()
            for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]

        self.assertTrue(entries, "Python lock file must not be empty")
        self.assertTrue(
            all("==" in entry for entry in entries),
            "Every Python package must have an exact version",
        )
        names = {entry.split("==", 1)[0].lower().replace("_", "-") for entry in entries}
        self.assertTrue(
            {"httpx", "python-dotenv", "pydantic"}.issubset(names),
            "Required API dependency pins are missing",
        )


if __name__ == "__main__":
    unittest.main()

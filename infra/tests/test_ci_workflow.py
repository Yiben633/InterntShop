"""Keep the GitHub quality workflow valid and connected to local quality gates."""

import unittest
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/quality.yml"


class QualityWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)

    def test_workflow_runs_for_push_pull_request_and_manual_dispatch(self):
        self.assertEqual(set(self.workflow["on"]), {"push", "pull_request", "workflow_dispatch"})

    def test_web_job_installs_lockfile_and_runs_contract_gate_then_build(self):
        self.assertIn("web", self.workflow["jobs"])
        steps = self.workflow["jobs"]["web"]["steps"]
        commands = [step.get("run", "") for step in steps]
        self.assertTrue(any("npm ci --prefix apps/web" in command for command in commands))
        self.assertIn("npm --prefix apps/web run check", commands)
        self.assertIn("npm --prefix apps/web run build", commands)

    def test_python_job_keeps_lint_types_and_offline_tests(self):
        self.assertIn("python", self.workflow["jobs"])
        steps = self.workflow["jobs"]["python"]["steps"]
        commands = [step.get("run", "") for step in steps]
        self.assertTrue(any("ruff check" in command for command in commands))
        self.assertTrue(any("mypy apps/api" in command for command in commands))
        self.assertTrue(any("mypy app.py provider.py run_live.py" in command for command in commands))
        self.assertTrue(any("run_offline_api.py" in command for command in commands))
        self.assertIn("python -X utf8 -B -m unittest discover -s IntentShop-Gemini -p test_phase1.py -v", commands)


if __name__ == "__main__":
    unittest.main()

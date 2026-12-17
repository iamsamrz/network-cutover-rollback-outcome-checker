import contextlib
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from outcome import assess, evaluate_checks, main, read_json, rollback_started

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
EVALUATOR = Path(os.environ.get("CUTOVER_EVALUATOR", ROOT.parent /
                                "network-cutover-check-evaluator/evaluator.py"))
COMPLETED = "2026-12-19T22:38:00-05:00"
AT = "2026-12-19T22:42:00-05:00"


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.timeline = read_json(EXAMPLES / "timeline-report.json")
        self.rules = read_json(EXAMPLES / "baseline.json")
        self.observations = read_json(EXAMPLES / "recovered.json")

    def args(self, case):
        return [
            "--timeline", str(EXAMPLES / "timeline-report.json"),
            "--baseline", str(EXAMPLES / "baseline.json"),
            "--observations", str(EXAMPLES / f"{case}.json"),
            "--evaluator", str(EVALUATOR), "--completed-at", COMPLETED, "--at", AT,
        ]

    def test_demo_outcomes_in_json_and_markdown(self):
        for case, code, state, title in [
            ("recovered", 0, "pass", "RECOVERED"),
            ("incomplete", 1, "fail", "RECOVERY INCOMPLETE"),
            ("pending", 3, "pending", "PENDING VERIFICATION"),
        ]:
            with self.subTest(case=case):
                args = self.args(case)
                result = subprocess.run([sys.executable, str(ROOT / "outcome.py"), *args],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report["outcome"], case)
                self.assertEqual(report["rollback_decision_at"], "2026-12-20T03:35:00+00:00")
                self.assertEqual(report["rollback_completed_at"], "2026-12-20T03:38:00+00:00")
                neighbor = report["checks"]["Site B routing neighbor"]
                self.assertEqual(neighbor["status"], state)
                self.assertEqual(neighbor["expected"], "established")
                self.assertEqual(neighbor["observed"], "down" if case == "incomplete" else "established")
                for fmt in ("json", "markdown"):
                    with contextlib.redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(main([*args, "--format", fmt]), code)
                    if fmt == "markdown":
                        self.assertIn(f"**{title}**", output.getvalue())
                        self.assertIn(neighbor["reason"], output.getvalue())
                    else:
                        self.assertEqual(json.loads(output.getvalue()), report)

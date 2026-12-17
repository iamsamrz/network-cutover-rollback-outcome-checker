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

    def test_no_fresh_evidence(self):
        for observed_at, reason in [
            (None, "Observation missing"),
            ("2026-12-19T22:37:59-05:00", "Observation was taken at or before rollback completion"),
            (COMPLETED, "Observation was taken at or before rollback completion"),
            ("2026-12-19T22:42:01-05:00", "Observation is stale or future-dated"),
        ]:
            with self.subTest(observed_at=observed_at):
                self.observations.pop("site-b.neighbor", None)
                if observed_at is not None:
                    self.observations["site-b.neighbor"] = {"observed_at": observed_at, "value": "established"}
                report = assess(self.timeline, self.rules, self.observations, COMPLETED, AT, EVALUATOR)
                self.assertEqual(report["outcome"], "pending")
                self.assertEqual(report["checks"]["Site B routing neighbor"]["reason"], reason)

    def test_fresh_mismatch_takes_precedence_over_pending(self):
        self.observations.pop("site-a.uplink")
        self.observations["site-b.neighbor"]["value"] = "down"
        report = assess(self.timeline, self.rules, self.observations, COMPLETED, AT, EVALUATOR)
        self.assertEqual(report["outcome"], "incomplete")
        self.assertEqual(report["checks"]["Site A uplink"]["status"], "pending")

    def test_invalid_timeline_or_order(self):
        for fields, message in [
            ({"decision_changes": []}, "no ROLL BACK"),
            ({"steps": []}, "no verified"),
        ]:
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, message):
                rollback_started({**self.timeline, **fields})
        false_report = copy.deepcopy(self.timeline)
        false_report["steps"][-1]["verification"]["status"] = "mismatch"
        with self.assertRaisesRegex(ValueError, "no verified"):
            rollback_started(false_report)
        for completion, at in [
            ("2026-12-19T22:34:00-05:00", AT), (COMPLETED, "2026-12-19T22:37:00-05:00"),
            (COMPLETED, None), (COMPLETED, "2026-12-19T22:42:00"),
        ]:
            with self.subTest(completion=completion, at=at), self.assertRaises(ValueError):
                assess(self.timeline, self.rules, self.observations, completion, at, EVALUATOR)

    def test_invalid_observations(self):
        for observations in ([], {"x": None}, {"x": {"value": 0}},
                             {"x": {"value": None, "observed_at": AT}}):
            with self.subTest(observations=observations), self.assertRaises(ValueError):
                assess(self.timeline, self.rules, observations, COMPLETED, AT, EVALUATOR)

    def test_corrupt_input_and_bad_evaluator_responses(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text('{"x":1,"x":2}')
            args = self.args("recovered")
            args[args.index("--observations") + 1] = str(path)
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main(args), 2)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("duplicate JSON key", err.getvalue())
        for exit_code, stdout, message in [
            (2, "", "exited 2"), (0, '{"checks":[]}', "invalid checks"),
            (0, '{"checks":{}}', "invalid checks"),
            (0, json.dumps({"checks": {name: "unexpected" for name in self.rules}}), "invalid checks"),
        ]:
            with self.subTest(stdout=stdout), patch("outcome.subprocess.run", return_value=
                 subprocess.CompletedProcess([], exit_code, stdout, "bad data")):
                with self.assertRaisesRegex(ValueError, message):
                    evaluate_checks(self.rules, {}, AT, EVALUATOR)

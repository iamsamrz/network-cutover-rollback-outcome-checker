"""Check whether post-rollback observations confirm service recovery."""

import argparse
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import subprocess
import sys
import tempfile


EXIT_CODES = {"recovered": 0, "incomplete": 1, "pending": 3}


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamps must contain a UTC offset")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if parsed.utcoffset() is None:
        raise ValueError("timestamps must contain a UTC offset")
    return parsed.astimezone(timezone.utc)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


def rollback_started(timeline):
    transitions = [timestamp(change["at"]) for change in timeline["decision_changes"]
                   if change["to"] == "roll_back"]
    if not transitions:
        raise ValueError("timeline has no ROLL BACK transition")
    latest = max(transitions)
    if not any(timestamp(step["at"]) == latest
               and step["decision"]["decision"] == "roll_back"
               and step["verification"]["status"] == "verified"
               for step in timeline["steps"]):
        raise ValueError("latest ROLL BACK transition has no verified replay record")
    return latest


def evaluate_checks(rules, eligible, evaluated_at, evaluator):
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        rule_file, observation_file = directory / "rules.json", directory / "observations.json"
        rule_file.write_text(json.dumps(rules), encoding="utf-8")
        observation_file.write_text(json.dumps(eligible), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-I", str(evaluator.resolve()), "--rules", str(rule_file),
             "--observations", str(observation_file), "--at", evaluated_at],
            cwd=directory, capture_output=True, text=True, timeout=30,
        )
    if result.returncode:
        raise ValueError(f"Check Evaluator exited {result.returncode}: {result.stderr.strip()}")
    checks = json.loads(result.stdout, object_pairs_hook=unique_keys)["checks"]
    if not isinstance(checks, dict) or checks.keys() != rules.keys() or any(
        status not in ("pass", "fail", "pending") for status in checks.values()
    ):
        raise ValueError("Check Evaluator returned an invalid checks report")
    return checks


def assess(timeline, rules, observations, completed_at, evaluated_at, evaluator):
    started = rollback_started(timeline)
    completed = timestamp(completed_at)
    now = timestamp(evaluated_at)
    if not started <= completed <= now:
        raise ValueError("rollback decision, completion, and evaluation must be in order")
    if not isinstance(observations, dict):
        raise ValueError("observations must be an object")
    eligible = {}
    for metric, record in observations.items():
        if not isinstance(record, dict) or record.keys() != {"observed_at", "value"}:
            raise ValueError(f"{metric}: observation must contain observed_at and value")
        if type(record["value"]) not in (str, bool, int):
            raise ValueError(f"{metric}: observed value must be a string, boolean, or integer")
        if timestamp(record["observed_at"]) > completed:
            eligible[metric] = record

    checks = evaluate_checks(rules, eligible, now.isoformat(), evaluator)
    results = {}
    for name, status in sorted(checks.items()):
        rule = rules[name]
        metric = rule["metric"]
        record = observations.get(metric)
        if record is None:
            reason = "Observation missing"
        elif metric not in eligible:
            reason = "Observation was taken at or before rollback completion"
        elif status == "pending":
            reason = "Observation is stale or future-dated"
        elif status == "fail":
            reason = "Fresh observation differs from baseline"
        else:
            reason = "Fresh observation matches baseline"
        results[name] = {
            "status": status,
            "reason": reason,
            "expected": rule["expected"],
            "observed": record["value"] if record is not None else None,
            "observed_at": record["observed_at"] if record is not None else None,
        }
    statuses = set(checks.values())
    if "fail" in statuses:
        outcome = "incomplete"
    elif "pending" in statuses:
        outcome = "pending"
    else:
        outcome = "recovered"
    return {
        "outcome": outcome,
        "rollback_decision_at": started.isoformat(),
        "rollback_completed_at": completed.isoformat(),
        "evaluated_at": now.isoformat(),
        "checks": results,
    }


def markdown_text(value):
    return "".join("\\" + char if char in "\\`*_{}[]~|" else char
                   for char in escape(value, quote=False))


def markdown(report):
    labels = {"recovered": "RECOVERED", "incomplete": "RECOVERY INCOMPLETE",
              "pending": "PENDING VERIFICATION"}
    lines = [
        "# Rollback outcome", "", f"**{labels[report['outcome']]}**", "",
        f"- Rollback decision: {report['rollback_decision_at']}",
        f"- Rollback completed: {report['rollback_completed_at']}",
        f"- Evaluated at: {report['evaluated_at']}", "", "## Baseline checks", "",
    ]
    for name, check in report["checks"].items():
        label = markdown_text(json.dumps(name)[1:-1])
        expected = markdown_text(json.dumps(check["expected"]))
        observed = markdown_text(json.dumps(check["observed"]))
        lines.append(f"- **{check['status'].upper()}** {label}. {check['reason']}. "
                     f"Expected {expected}, observed {observed}.")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("timeline", "baseline", "observations", "evaluator"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--completed-at", required=True)
    parser.add_argument("--at", required=True)
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    args = parser.parse_args(argv)
    try:
        report = assess(read_json(args.timeline), read_json(args.baseline), read_json(args.observations),
                        args.completed_at, args.at, args.evaluator)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError,
            subprocess.TimeoutExpired) as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 2
    print(markdown(report) if args.format == "markdown" else json.dumps(report, indent=2))
    return EXIT_CODES[report["outcome"]]


if __name__ == "__main__":
    sys.exit(main())

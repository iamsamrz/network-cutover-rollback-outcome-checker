# Network Cutover Rollback Outcome Checker

[![Tests](https://github.com/iamsamrz/network-cutover-rollback-outcome-checker/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/iamsamrz/network-cutover-rollback-outcome-checker/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/iamsamrz/network-cutover-rollback-outcome-checker)](https://github.com/iamsamrz/network-cutover-rollback-outcome-checker/releases/latest)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue)](#quick-start)
[![Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamsamrz%2Fnetwork-cutover-rollback-outcome-checker%2Fcoverage-badge%2Fcoverage-badge.json)](https://github.com/iamsamrz/network-cutover-rollback-outcome-checker/actions/workflows/tests.yml)

Check whether fresh observations after rollback confirm that network services recovered. The CLI reads a verified ROLL BACK transition from a timeline report and uses the released Check Evaluator to compare post-rollback observations against a baseline. It runs offline.

## Quick start

From the repository root, use Python 3.9 or later and check out the tested evaluator in a sibling directory.

```sh
git clone --branch v1.0.0 --depth 1 https://github.com/iamsamrz/network-cutover-check-evaluator.git ../network-cutover-check-evaluator
python3 outcome.py --timeline examples/timeline-report.json --baseline examples/baseline.json \
  --observations examples/recovered.json --evaluator ../network-cutover-check-evaluator/evaluator.py \
  --completed-at 2026-12-19T22:38:00-05:00 --at 2026-12-19T22:42:00-05:00 \
  --format markdown
```

The fictional two-site timeline records ROLL BACK at 10:35 p.m. local time (UTC−05:00). Rollback completes at 10:38 p.m. and recovery is assessed at 10:42 p.m. Switch the observations file to replay each outcome. Use `--format json` for the machine-readable report.

| Observations | Site B routing neighbor | Outcome | Exit |
| --- | --- | --- | --- |
| `recovered.json` | Fresh reading shows it established | RECOVERED | 0 |
| `incomplete.json` | Fresh reading shows it down | RECOVERY INCOMPLETE | 1 |
| `pending.json` | Only a stale reading is available | PENDING VERIFICATION | 3 |

## Decision rules

- Observation timestamps must be strictly after the supplied rollback completion time. The evaluator applies each baseline check’s maximum age at the supplied evaluation time.
- Any fresh mismatch means recovery is incomplete. Otherwise, missing, pre-completion, stale, or future-dated readings leave verification pending. All checks must pass to confirm recovery.
- Decision time comes from the latest ROLL BACK transition with a matching verified step in the supplied timeline report. Rollback completion is supplied by the operator and must fall between the decision and evaluation times.
- Invalid input exits 2 with an error on stderr. Use evidence and baseline expectations from the same change, and run the evaluator from a trusted checkout.

CI regenerates the two-site timeline using the pinned [Timeline Replayer v1.0.0](https://github.com/iamsamrz/network-cutover-timeline-replayer/releases/tag/v1.0.0) and its released dependencies. See the [changelog](CHANGELOG.md) and [contribution guide](CONTRIBUTING.md).

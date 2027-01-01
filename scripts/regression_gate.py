"""Fail-closed offline regression gate; no production calls or credentials."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "regression" / "baseline.json"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def frozen_errors(frozen):
    errors = []
    for path, expected in frozen.items():
        try:
            observed = git("rev-parse", f"HEAD:{path}")
            if observed != expected:
                errors.append(f"Frozen object changed: {path}")
            # Detect staged/unstaged changes and untracked source files.
            if git("status", "--porcelain", "--untracked-files=all", "--", path):
                errors.append(f"Frozen worktree is dirty: {path}")
        except subprocess.CalledProcessError:
            errors.append(f"Frozen path missing: {path}")
    return errors


def junit_cases(path):
    result = {}
    for case in ET.parse(path).getroot().iter("testcase"):
        key = (case.attrib["classname"], case.attrib["name"])
        if key in result:
            raise ValueError(f"Duplicate test ID: {key}")
        result[key] = not any(case.find(tag) is not None for tag in ("failure", "error", "skipped"))
    if not result:
        raise ValueError("No executed tests in JUnit report")
    return result


def compare_junit(expected, actual):
    required = {(group, name) for group, names in expected.items() for name in names}
    if not required:
        raise ValueError("Empty baseline inventory")
    absent = required - actual.keys()
    bad = {key for key, passed in actual.items() if not passed}
    return [f"Missing baseline test: {key}" for key in sorted(absent)] + [
        f"Failed, errored, or skipped test: {key}" for key in sorted(bad)
    ]


def compare_live(baseline, candidate, commit):
    """Compare independently reviewed case verdicts, not model self-scores.

    This is a release checklist gate on private reviewed evidence, not a live runner.
    It intentionally never treats blocked cases as verified passes.
    """
    errors = []
    for key in ("dataset_sha256", "as_of", "model", "suite_id", "role"):
        if not baseline.get(key) or baseline.get(key) != candidate.get(key):
            errors.append(f"Live evaluation scope differs: {key}")
    if candidate.get("commit") != commit:
        errors.append("Candidate evaluation is not for current commit")
    if not candidate.get("reviewer") or candidate.get("same_thread") is not True:
        errors.append("Independent review and same-thread evidence required")
    ranks = {"FAIL": 0, "PARTIAL": 1, "PASS": 2}
    before, after = baseline.get("cases", {}), candidate.get("cases", {})
    if not before:
        errors.append("Empty live baseline")
    if set(after) != set(before):
        errors.append("Live case inventory changed")
    for key, old in before.items():
        new = after.get(key)
        if new not in ranks:
            errors.append(f"Live case {key} blocked, missing or unreviewed")
        elif old in ranks and ranks[new] < ranks[old]:
            errors.append(f"Live case {key} regressed from {old} to {new}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "eval-results" / "regression")
    parser.add_argument("--live-candidate", type=Path, help="Private independently reviewed live verdicts")
    parser.add_argument("--require-live", action="store_true", help="Also require non-regressing reviewed live evidence")
    args = parser.parse_args()
    baseline = json.loads(MANIFEST.read_text())
    errors = frozen_errors(baseline["frozen"])
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    report = output / "junit.xml"
    report.unlink(missing_ok=True)
    env = dict(os.environ)
    # Only dummy local authentication; explicitly disable external LLM keys.
    env.update(JWT_SECRET=secrets.token_hex(32), OPENROUTER_API_KEY="", GEMINI_API_KEY="",
               PYTHONPATH=str(ROOT / "backend") + os.pathsep + env.get("PYTHONPATH", ""))
    # Discover new tests in the V4 suite automatically, while keeping baseline
    # inventory mandatory. Infrastructure-dependent tests are accounted for separately.
    files = sorted(set(baseline["test_files"]) | {
        str(p.relative_to(ROOT)) for p in (ROOT / "backend/tests").glob("test_chatbot_v4*.py")
    } | {"regression/test_gate.py"})
    proc = subprocess.run([sys.executable, "-m", "pytest", "--noconftest", "-q",
                           *files, f"--junitxml={report}"], cwd=ROOT, env=env)
    try:
        actual = junit_cases(report)
        errors += compare_junit(baseline["passed_tests"], actual)
    except (OSError, ValueError, ET.ParseError) as exc:
        actual = {}
        errors.append(f"Invalid or missing test report: {exc}")
    if proc.returncode:
        errors.append(f"pytest exit status {proc.returncode}")
    errors += frozen_errors(baseline["frozen"])
    if args.require_live or args.live_candidate:
        if not args.live_candidate:
            errors.append("Live evidence required but not supplied")
        else:
            try:
                reference = json.loads((ROOT / "regression/live_reference.json").read_text())
                candidate = json.loads(args.live_candidate.read_text())
                if git("status", "--porcelain", "--untracked-files=normal"):
                    errors.append("Live release candidate worktree is not clean")
                errors += compare_live(reference, candidate, git("rev-parse", "HEAD"))
            except (OSError, ValueError) as exc:
                errors.append(f"Cannot validate live evidence: {exc}")
    result = {"commit": git("rev-parse", "HEAD"), "offline_passed": sum(actual.values()),
              "offline_total": len(actual), "baseline_count": sum(map(len, baseline["passed_tests"].values())),
              "live_review_requested": bool(args.require_live or args.live_candidate),
              "errors": errors, "status": "FAIL" if errors else "PASS"}
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    if not (args.require_live or args.live_candidate):
        print("Offline regression only; not a live accuracy or deployment certificate.")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())

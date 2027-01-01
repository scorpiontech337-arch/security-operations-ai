from pathlib import Path
import importlib.util

spec = importlib.util.spec_from_file_location("gate", Path(__file__).resolve().parents[1] / "scripts/regression_gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def test_missing_and_skipped_baseline_cannot_pass():
    errors = gate.compare_junit({"suite": ["test_a", "test_b"]}, {("suite", "test_a"): False})
    assert len(errors) == 2
    assert any("Missing" in e for e in errors)
    assert any("skipped" in e for e in errors)


def test_new_passes_allowed_but_new_failures_rejected():
    expected = {"suite": ["old"]}
    assert not gate.compare_junit(expected, {("suite", "old"): True, ("suite", "new"): True})
    assert gate.compare_junit(expected, {("suite", "old"): True, ("suite", "new"): False})


def test_junit_empty_or_duplicate_fails(tmp_path):
    import pytest
    report = tmp_path / "report.xml"
    report.write_text("<testsuite/>")
    with pytest.raises(ValueError):
        gate.junit_cases(report)
    report.write_text('<testsuite><testcase classname="a" name="x"/><testcase classname="a" name="x"/></testsuite>')
    with pytest.raises(ValueError):
        gate.junit_cases(report)


def test_frozen_paths_reject_hash_or_worktree_change(monkeypatch):
    def fake(*a):
        return "bad" if a[0] == "rev-parse" else " M file"
    monkeypatch.setattr(gate, "git", fake)
    assert len(gate.frozen_errors({"file": "expected"})) == 2


def test_live_comparison_requires_same_scope_complete_and_no_regressions():
    base = dict(dataset_sha256="d", suite_id="s", as_of="date", model="m", role="admin",
                cases={"1": "PASS", "2": "BLOCKED", "3": "PARTIAL"})
    after = dict(base, commit="abc", reviewer="reviewer", same_thread=True,
                 cases={"1": "PASS", "2": "PASS", "3": "PASS"})
    assert not gate.compare_live(base, after, "abc")
    for update in ({"commit": "wrong"}, {"model": "other"}, {"same_thread": False},
                   {"cases": {"1": "FAIL", "2": "BLOCKED", "3": "PARTIAL"}},
                   {"cases": {"1": "PASS"}}):
        assert gate.compare_live(base, dict(after, **update), "abc")

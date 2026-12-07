from kestrel.evals.gate import compare, load_baseline, save_baseline


def _r(passed: int, failed: int, na: int = 0) -> dict:
    rated = passed + failed
    return {"pass": passed, "fail": failed, "n/a": na, "rate": passed / rated if rated else None}


BASE = {"cited": _r(3, 3, 14), "finished": _r(20, 0)}


def test_gate_passes_equal():
    assert compare(BASE, dict(BASE)) == ([], [])


def test_gate_fails_on_drop_beyond_tolerance():
    worse = {**BASE, "cited": _r(2, 4, 14)}           # 50% -> 33%
    problems, _ = compare(BASE, worse)
    assert problems == ["cited: pass rate 50% -> 33% (3/6 -> 2/6)"]
    assert compare(BASE, worse, tolerance=0.2) == ([], [])
    assert compare(BASE, {**BASE, "cited": _r(4, 2, 14)}) == ([], [])  # better is fine


def test_gate_fails_on_missing_grader():
    """Renaming or deleting a grader must not silently remove a check (Review Focus 5)."""
    problems, _ = compare(BASE, {"finished": _r(20, 0)})
    assert problems == ["cited: in the baseline but missing from this run"]


def test_gate_new_grader_is_reported_not_failed():
    problems, notes = compare(BASE, {**BASE, "prices_in_pounds": _r(0, 5, 15)})
    assert problems == [] and notes == ["prices_in_pounds: new grader (0/5 pass); not in the baseline"]


def test_gate_fails_when_fewer_cases_are_checked():
    """A rate that holds while it covers fewer cases is not the same rate: re-baseline on purpose."""
    problems, _ = compare(BASE, {**BASE, "cited": _r(1, 1, 18)})
    assert problems == ["cited: checked 2 cases, baseline checked 6"]
    problems, _ = compare(BASE, {**BASE, "cited": _r(0, 0, 20)})
    assert problems == ["cited: checked 0 cases, baseline checked 6"]


def test_baseline_round_trip(tmp_path):
    p = tmp_path / "baseline.json"
    save_baseline(BASE, p, run="dev")
    assert load_baseline(p) == BASE

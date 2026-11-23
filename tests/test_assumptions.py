"""Non-vacuity of contracts and the load-bearing-assumption report (plan M1)."""
import copy
import json
from pathlib import Path

from semadapt.checks import assumption_report, run_checks
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project

SENSOR = Path(__file__).resolve().parent.parent / "projects" / "sensor"
REF = json.loads((SENSOR / "reference" / "contracts.json").read_text())


def checked(extra_requires: dict, which="AB"):
    d = copy.deepcopy(REF)
    for f, rs in extra_requires.items():
        d["functions"][f]["requires"] += rs
    p = load_project(SENSOR)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(d), "test") == []
    return p, st, [f for f in run_checks(p, st, which)]


def test_contradictory_requires_is_vacuous_not_proved():
    # before non-vacuity, B reported "proved for all input sizes" here
    _, st, fs = checked({"mean": ["n > 3", "n < 2"]})
    vac = [f for f in fs if f.subject == "mean" and f.verdict == "vacuous"]
    assert vac and vac[0].counterexample["conflicting requires"] == ["n > 3", "n < 2"]
    assert st.functions["mean"].mapping_status == "vacuous"
    assert not any(f.check == "B" and f.subject == "mean" for f in fs)   # not evaluated on an empty domain


def test_requires_satisfiable_only_beyond_the_bound_is_not_validated():
    _, st, fs = checked({"mean": ["n > 5"]})          # N = 2 in sensor
    assert any(f.subject == "mean" and f.verdict == "unchecked" for f in fs)
    assert st.functions["mean"].mapping_status == "inconclusive"


def test_reference_contracts_are_not_vacuous():
    _, st, fs = checked({})
    assert not any(f.verdict in ("vacuous", "unchecked") for f in fs)


def test_assumption_report_marks_needed_and_unused_clauses():
    p, st, _ = checked({"mean": ["n <= 100", "n >= 0"]})
    rows = {r["clause"]: r for r in assumption_report(p, st, "mean")}
    assert rows["ValidRegion(a, n)"]["status"] == "needed" and rows["ValidRegion(a, n)"]["by"] == "A"
    # no counterexample within N = 2, but the proof that `long s += a[i]` never overflows needs it (M3)
    assert rows["n <= 100"]["status"] == "proof" and "undefined behaviour" in rows["n <= 100"]["detail"]
    assert rows["n >= 0"]["status"] == "unused"
    assert any(r["status"] == "model" and r["clause"].startswith("terminates (proved: ranking L0: n - i)")
               for r in rows.values())
    assert st.functions["mean"].assumptions        # stored in the state


def test_overflow_bounds_are_needed_with_a_witness():
    p, st, _ = checked({})
    rows = {r["clause"]: r for r in assumption_report(p, st, "calibrate")}
    r = rows["value <= 10000"]
    assert r["status"] == "needed" and "overflow" in r["detail"] and r["counterexample"]["x"]

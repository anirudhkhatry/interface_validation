"""CBMC back end, W2-proof (docs/milestones/CBMC_proof.md): unbounded proofs with CBMC's code
contracts — function contracts (--enforce-contract), loop contracts (--apply-loop-contracts),
the summary route of check B (--replace-call-with-contract) and fixed-trip-count unwinding.
Skipped when `cbmc` is not installed."""
import json
import shutil
from pathlib import Path

import pytest

from semadapt import checks
from semadapt.checks import run_checks
from semadapt.cbmc import contracts as C
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project

pytestmark = pytest.mark.skipif(shutil.which("cbmc") is None or shutil.which("goto-instrument") is None,
                                reason="cbmc is not installed")

ROOT = Path(__file__).resolve().parent.parent
BYTES = ROOT / "projects" / "bytes"
LOOPS = ROOT / "projects" / "loops"


def context(root, text=None, functions=None):
    p = load_project(root)
    p.backend = "cbmc"
    if functions is not None:
        p.migrate = list(functions)
    st = init_state(p)
    problems = apply_proposal(st, text or (Path(root) / "reference" / "contracts.json").read_text(), "test")
    assert [x for x in problems if not x.startswith("unknown function")] == []
    return p, st, checks.Context(p, st)


def checked(root, which="AB", functions=None, text=None):
    p, st, _ = context(root, text, functions)
    fs = run_checks(p, st, which)
    by = {}
    for f in fs:
        by.setdefault((f.check, f.subject), []).append(f)
    return st, by


def main_a(by, name):
    [f] = [f for f in by[("A", name)] if f.obligation == C.OB_A]
    return f


def copy_project(tmp_path, root, c_edit=None, contracts_edit=None):
    d = tmp_path / Path(root).name
    shutil.copytree(root, d)
    if c_edit:
        for c in d.glob("*.c"):
            c.write_text(c_edit(c.read_text()))
    if contracts_edit:
        ref = d / "reference" / "contracts.json"
        data = json.loads(ref.read_text())
        contracts_edit(data)
        ref.write_text(json.dumps(data))
    return d


# ---------------------------------------------------------------- function + loop contracts


def test_sum_bytes_is_proved_with_a_prefix_sum_loop_invariant():
    _, _, cx = context(BYTES)
    r = C.prove_a(cx, "sum_bytes")
    assert r.ok, r.detail
    [inv] = r.invariants.values()
    assert "total = Sum(data[0:i]) as 32 bits" in inv and "i <= len" in inv
    assert r.terminates and "decreases" in r.detail
    # the wrapping sum needs no bound on len; the exact (non-wrapping) one is not kept
    assert "total = Sum(data[0:i])" not in inv


def test_sum_bytes_is_certified_through_run_checks():
    st, by = checked(BYTES, functions=["sum_bytes", "stored_length"])
    for name in ("sum_bytes", "stored_length"):
        a, [b] = main_a(by, name), by[("B", name)]
        assert a.ok and a.exhaustive and "CBMC" in a.detail, a.detail
        assert b.ok and b.exhaustive, b.detail
    assert "summary route" in by[("B", "sum_bytes")][0].detail
    assert "--enforce-contract" in main_a(by, "sum_bytes").detail


def test_make_bytes_copy_and_frames_are_proved():
    _, _, cx = context(BYTES)
    r = C.prove_a(cx, "make_bytes")
    assert r.ok, r.detail
    [inv] = r.invariants.values()
    assert "data[0:i] = src[0:i]" in inv and "data[i:] unchanged" in inv


def test_sum2_two_loops_and_bubble_nested_loops():
    _, _, cx = context(LOOPS)
    r = C.prove_a(cx, "sum2")
    assert r.ok, r.detail
    assert any("@entry" in n for v in r.invariants.values() for n in v)     # the second loop continues t
    rb = C.prove_a(cx, "bubble")
    assert rb.ok, rb.detail
    assert len(rb.invariants) == 2 and rb.terminates


# ---------------------------------------------------------------- negative cases


def test_wrong_invariant_is_not_a_proof(monkeypatch):
    _, _, cx = context(BYTES)
    orig = C.make_candidates

    def only_wrong(cx_, name, b, loops, xvars):
        orig(cx_, name, b, loops, xvars)
        for lp in loops:
            lp.cands = [("total == i", "(total == (uint32_t)i)")]
            lp.extra = set()
    monkeypatch.setattr(C, "make_candidates", only_wrong)
    r = C.prove_a(cx, "sum_bytes")
    assert not r.ok


def test_wrong_obligation_that_holds_within_the_bound_is_not_proved(tmp_path):
    # Return <= 3 * 255 holds for len <= N = 3 (every bounded check passes), not for all lengths
    def edit(d):
        d["functions"]["sum_bytes"]["obligations"] = ["Return <= 765"]
    root = copy_project(tmp_path, BYTES, contracts_edit=edit)
    st, by = checked(root, "A", functions=["sum_bytes"])
    f = main_a(by, "sum_bytes")
    assert f.ok and not f.exhaustive and "CBMC proof" in f.detail


def test_bug_beyond_the_bound_is_not_proved(tmp_path):
    root = copy_project(tmp_path, BYTES, c_edit=lambda s: s.replace(
        "total += data[i];", "total += data[i];\n        if (i == 70000) total++;"))
    _, _, cx = context(root)
    assert not C.prove_a(cx, "sum_bytes").ok
    st, by = checked(root, "A", functions=["sum_bytes"])
    f = main_a(by, "sum_bytes")
    assert f.ok and not f.exhaustive          # the bounded verdict stays


def test_undefined_behaviour_beyond_the_bound_is_not_proved(tmp_path):
    root = copy_project(tmp_path, BYTES, c_edit=lambda s: s.replace(
        "total += data[i];", "total += data[i];\n        if (i == 70000) total += data[len];"))
    _, _, cx = context(root)
    r = C.prove_a(cx, "sum_bytes")
    assert not r.ok


def test_proofs_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("SEMADAPT_CBMC_PROOFS", "0")
    st, by = checked(BYTES, "A", functions=["stored_length"])
    assert not main_a(by, "stored_length").exhaustive


# ---------------------------------------------------------------- CRUST-bench entries


def test_ltre_loop_free_functions_are_certified():
    st, by = checked(ROOT / "datasets" / "LTRE")
    for name in ("bitset_get", "bitset_set"):
        a, [b] = main_a(by, name), by[("B", name)]
        assert a.exhaustive and b.exhaustive, (a.detail, b.detail)
        assert "two-copy harness with unbounded inputs" in b.detail


def test_libm17_golay_fixed_trip_count_is_unwound():
    st, by = checked(ROOT / "datasets" / "libm17", functions=["golay24_encode"])
    a, [b] = main_a(by, "golay24_encode"), by[("B", "golay24_encode")]
    assert a.exhaustive and b.exhaustive
    assert "--unwind 14" in a.detail or "CBMC" in a.detail


def test_constant_trip_counts():
    from pycparser import c_parser
    ast = c_parser.CParser().parse("void f(void) { for (unsigned char i = 0; i < 12; i++) {} "
                                   "for (int j = 2; j <= 5; ++j) {} for (int k = 0; k < 4; k++) k++; }")
    fors = ast.ext[0].body.block_items
    assert [C.constant_trip(n) for n in fors] == [12, 4, None]

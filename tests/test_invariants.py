"""Invariant vocabulary and termination (plan M3): Sum bounds, overflow-bound / exact-sum /
frame / prefix-map templates, FrameOutside, proposed (LLM) invariants, ranking functions."""
import copy
import json
from pathlib import Path

import pytest

from semadapt import dsl, spec, summaries
from semadapt.checks import Context, model_assumptions, run_checks
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project
from semadapt.syntax import SyntaxError_, parse_term, print_term

ROOT = Path(__file__).resolve().parent.parent
BYTES = ROOT / "projects" / "bytes"
SENSOR = ROOT / "projects" / "sensor"
REF = json.loads((BYTES / "reference" / "contracts.json").read_text())
SENSOR_REF = json.loads((SENSOR / "reference" / "contracts.json").read_text())
NOTE_BOUND = "len <= 16843009"          # ⌊UINT32_MAX / 255⌋
EXACT = "Return as i128 == Sum(Pre(Slice(data, len)))"


def _summary(root, contracts, fname, source=None, complete=False):
    p = load_project(root)
    if source is not None:
        from semadapt.cfront import parse_c
        p.program = parse_c(source)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(contracts), "test") == []
    cx = Context(p, st)
    props = [(t, parse_term(t, cx.structs)) for t in st.functions[fname].contract.invariants]
    return p, summaries.prove(p.program, fname, cx.contracts[fname], cx.loop_cap, proposals=props, complete=complete)


def tmp_project(tmp_path, src, fns, N=3):
    (tmp_path / "x.c").write_text(src)
    (tmp_path / "migration.json").write_text(json.dumps(
        {"name": "x", "entry_points": list(fns), "observations": {f: ["ret"] for f in fns}, "N": N}))
    return tmp_path, {"types": "", "functions": fns}


def sum_bytes(requires=(NOTE_BOUND,), obligation=EXACT, invariants=()):
    d = copy.deepcopy(REF)
    f = d["functions"]["sum_bytes"]
    f["requires"] += list(requires)
    f["obligations"] = [obligation]
    f["invariants"] = list(invariants)
    return d


# ------------------------------------------------------------------ Sum bounds


@pytest.mark.parametrize("bits,signed", [(8, False), (32, True), (64, False), (64, True)])
def test_sum_bounds_lemma_is_proved_by_induction(bits, signed):
    lemma = spec.lemmas(spec.family(bits, signed))["sum_bounds"]
    assert lemma.prove(), lemma.failed


# ------------------------------------------------------------------ overflow bounds


def test_the_notes_invariant_and_exact_sum_with_the_overflow_bound():
    _, r = _summary(BYTES, sum_bytes(), "sum_bytes")
    assert r.proved, r.reason      # stage 1: wrapping sum, and Sum(d) <= 255·len < 2^32 at the exit (lemma)
    _, r = _summary(BYTES, sum_bytes(), "sum_bytes", complete=True)
    assert r.proved, r.reason
    # t = Sum(d[0:i]) ∧ 0 <= i <= |d| ∧ t <= 255 i
    for inv in ("total = Sum(data[0:i])", "i <= len", "total <= 255*i"):
        assert inv in r.invariant


def test_exact_sum_is_not_proved_without_the_bound():
    _, r = _summary(BYTES, sum_bytes(requires=()), "sum_bytes")
    assert not r.obligations and "total = Sum(data[0:i])" not in r.invariant


def test_exact_sum_with_a_bug_beyond_the_bound_is_not_proved():
    src = (BYTES / "bytes.c").read_text().replace("total += data[i];", "total += data[i]; if (i == 70000) total++;")
    _, r = _summary(BYTES, sum_bytes(), "sum_bytes", source=src)
    assert not r.obligations


def _mean(requires):
    d = copy.deepcopy(SENSOR_REF)
    d["functions"]["mean"]["requires"] += requires
    return d


def test_mean_has_no_undefined_behaviour_under_a_length_bound():
    _, r = _summary(SENSOR, _mean(["n <= 1000000"]), "mean")
    assert r.proved, r.reason      # s = Sum(a[0:i]) as 64 bits and |Sum(a[0:i])| <= 2^31·i (lemma)
    _, r = _summary(SENSOR, _mean(["n <= 1000000"]), "mean", complete=True)
    assert r.proved and "-2147483648*i <= s" in r.invariant and "s <= 2147483647*i" in r.invariant


def test_mean_without_a_bound_can_overflow_and_is_not_proved():
    _, r = _summary(SENSOR, _mean([]), "mean")
    assert not r.proved and "absence of undefined behaviour" in r.reason


# ------------------------------------------------------------------ frames


def test_frame_outside_syntax_round_trip_and_typing():
    t = parse_term("FrameOutside(data, n)")
    assert isinstance(t, dsl.FrameOutside) and print_term(t) == "FrameOutside(data, n)"
    d = copy.deepcopy(REF)
    d["functions"]["make_bytes"]["requires"].append("FrameOutside(data, n)")
    p = load_project(BYTES)
    st = init_state(p)
    apply_proposal(st, json.dumps(d), "test")
    fs = run_checks(p, st, "A")
    assert any(f.subject == "make_bytes" and not f.ok and "FrameOutside" in (f.detail + f.obligation) for f in fs)


def test_make_bytes_is_verified_with_frame_outside():
    p = load_project(BYTES)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(REF), "test") == []
    fs = {(f.check, f.subject): f for f in run_checks(p, st)}
    assert fs[("D", "make_bytes")].proved            # cells beyond n are unchanged: D needs no bound
    assert st.functions["make_bytes"].mapping_status == "certified"


def test_wrong_frame_outside_is_refuted_within_the_bound():
    d = copy.deepcopy(REF)
    d["functions"]["make_bytes"]["obligations"] = ["FrameOutside(data, 0)"]
    p = load_project(BYTES)
    st = init_state(p)
    apply_proposal(st, json.dumps(d), "test")
    fs = run_checks(p, st, "A")
    bad = [f for f in fs if f.subject == "make_bytes" and not f.ok]
    assert bad and bad[0].counterexample


def test_write_outside_beyond_the_bound_is_not_proved():
    d = copy.deepcopy(REF)
    d["functions"]["make_bytes"]["requires"] = ["ValidRegion(src, n)", "ValidRegion(data, n + 1)"]
    src = (BYTES / "bytes.c").read_text().replace(
        "data[i] = src[i];\n}", "data[i] = src[i];\n    if (n > 10) data[n] = 0;\n}")
    assert "data[n] = 0" in src
    _, r = _summary(BYTES, d, "make_bytes", source=src)
    assert not r.obligations


SRC = """#include <stdint.h>
#include <stddef.h>
void inc(const uint8_t *src, size_t n, int32_t *dst) { for (size_t i = 0; i < n; i++) dst[i] = src[i] + 1; }
void zero_down(int32_t *a, size_t n) { for (size_t i = n; i > 0; i--) a[i - 1] = 0; }
void fill_from(int32_t *a, size_t lo, size_t hi) { for (size_t i = lo; i < hi; i++) a[i] = 7; }
uint64_t twice(size_t n) { uint64_t s = 0; for (size_t i = 0; i < n; i++) s += 2; return s; }
uint64_t gcd(uint64_t x, uint64_t y) { while (x != y) { if (x > y) x -= y; else y -= x; } return x; }
uint32_t upto(uint8_t n) { uint32_t c = 0; for (uint8_t i = 0; i <= n; i++) c++; return c; }
uint32_t steps2(size_t n) { uint32_t c = 0; for (size_t i = 0; i != n; i += 2) c++; return c; }
size_t first_ge(const int32_t *a, size_t n, int32_t v) { size_t i = 0; while (1) { if (i >= n || a[i] >= v) break; i++; } return i; }
"""
FNS = {
    "inc": {"target": "fn inc(src: &[u8]) -> Vec<i32>", "requires": ["ValidRegion(src, n)", "ValidRegion(dst, n)"],
            "alpha": {"src": "Slice(src, n)"}, "beta_ret": "Post(VecView(dst, n))",
            "obligations": ["FrameOutside(dst, n)"]},
    "zero_down": {"target": "fn zero_down(a: &mut [i32])", "requires": ["ValidRegion(a, n)"],
                  "alpha": {"a": "SliceMut(a, n)"}, "beta_ret": "()", "beta_post": {"a": "Post(SliceMut(a, n))"},
                  "obligations": ["FrameOutside(a, n)"]},
    "fill_from": {"target": "fn fill_from(a: &mut [i32], lo: usize)", "requires": ["ValidRegion(a, hi)", "lo <= hi"],
                  "alpha": {"a": "SliceMut(a, hi)", "lo": "lo"}, "beta_ret": "()",
                  "beta_post": {"a": "Post(SliceMut(a, hi))"}, "obligations": ["Frame(Slice(a, lo))"]},
    "twice": {"target": "fn twice(n: usize) -> u64", "alpha": {"n": "n"}, "beta_ret": "Return",
              "obligations": ["Return == n + n"]},
    "gcd": {"target": "fn gcd(x: u64, y: u64) -> u64", "requires": ["x > 0", "y > 0"],
            "alpha": {"x": "x", "y": "y"}, "beta_ret": "Return"},
    "upto": {"target": "fn upto(n: u8) -> u32", "alpha": {"n": "n"}, "beta_ret": "Return"},
    "steps2": {"target": "fn steps2(n: usize) -> u32", "alpha": {"n": "n"}, "beta_ret": "Return"},
    "first_ge": {"target": "fn first_ge(a: &[i32], v: i32) -> usize", "requires": ["ValidRegion(a, n)"],
                 "alpha": {"a": "Slice(a, n)", "v": "v"}, "beta_ret": "Return", "obligations": ["Return <= n"]},
}


def _scratch(tmp_path, fname, complete=False, **change):
    fns = copy.deepcopy(FNS)
    fns[fname].update(change)
    root, d = tmp_project(tmp_path, SRC, fns)
    return _summary(root, d, fname, complete=complete)


def test_prefix_map_and_frames(tmp_path):
    _, r = _scratch(tmp_path, "inc", complete=True)
    assert r.proved and any(n.startswith("dst[0:i] = F(src[0:i])") for n in r.invariant), r.invariant
    _, r = _scratch(tmp_path, "zero_down")        # (stage 2: the M2 templates do not prove the frame)
    assert r.proved and "a unchanged outside [i, i@entry)" in r.invariant, r.invariant
    _, r = _scratch(tmp_path, "fill_from")
    assert r.proved and "i@entry <= i" in r.invariant and "a unchanged outside [i@entry, i)" in r.invariant, r.invariant


# ------------------------------------------------------------------ proposed invariants


def test_proposed_invariant_is_checked_and_used(tmp_path):
    _, r = _scratch(tmp_path, "twice")
    assert not r.obligations                       # no template relates s to i
    _, r = _scratch(tmp_path, "twice", invariants=["s == i + i"])
    assert r.proved and r.proposed == [("s == i + i", "kept at L0")]


def test_wrong_or_ill_formed_proposals_are_rejected(tmp_path):
    _, r = _scratch(tmp_path, "twice", invariants=["s == i", "nosuch == 1", "s == n + n"])
    st = dict(r.proposed)
    assert not r.obligations
    assert st["s == i"].startswith("rejected") and st["s == n + n"].startswith("rejected")
    assert "rejected" in st["nosuch == 1"] and "KeyError" in st["nosuch == 1"]


def test_proposed_invariants_round_trip_through_the_state(tmp_path):
    from semadapt.state import MigrationState
    p = load_project(BYTES)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(sum_bytes(invariants=["total as i128 == Sum(Pre(Slice(data, i)))"])),
                          "t") == []
    st.save(tmp_path / "s.json")
    back = MigrationState.load(tmp_path / "s.json")
    assert back.functions["sum_bytes"].contract.invariants == ["total as i128 == Sum(Pre(Slice(data, i)))"]
    assert "invariant  total as i128" in back.functions["sum_bytes"].contract.text()
    bad = sum_bytes(invariants=["total ==="])
    assert apply_proposal(init_state(p), json.dumps(bad), "t")      # a parse problem is reported


def test_proposed_note_invariant_is_kept():
    inv = "total as i128 == Sum(Pre(Slice(data, i)))"
    _, r = _summary(BYTES, sum_bytes(invariants=[inv]), "sum_bytes")
    assert r.proved and (inv, "kept at L0") in r.proposed


# ------------------------------------------------------------------ termination


def test_ranking_functions(tmp_path):
    _, r = _summary(BYTES, sum_bytes(), "sum_bytes")
    assert r.terminates and r.ranking == ["L0: len - i"]
    for f, rank in (("zero_down", "L0: i"), ("first_ge", "L0: n - i")):
        _, r = _scratch(tmp_path, f)
        assert r.terminates and r.ranking == [rank], (f, r.ranking)


@pytest.mark.parametrize("fname", ["gcd", "upto", "steps2"])
def test_termination_stays_an_assumption(tmp_path, fname):
    # gcd terminates but needs x + y; upto loops forever for n = 255; steps2 for odd n
    p, r = _scratch(tmp_path, fname)
    assert not r.terminates and "no ranking function found" in r.ranking[0]
    assert any(a.startswith("terminates (assumed") for a in model_assumptions(p, fname, r))


def test_wrapping_loop_terminates_under_a_bound(tmp_path):
    p, r = _scratch(tmp_path, "upto", requires=["n < 255"])
    assert r.terminates
    assert any(a.startswith("terminates (proved: ranking L0:") for a in model_assumptions(p, "upto", r))


# ------------------------------------------------------------------ permutations (Count under a store)


LOOPS = ROOT / "projects" / "loops"
PERM = "Sorted(Post(Slice(a, n))) == Sorted(Pre(Slice(a, n)))"


@pytest.mark.parametrize("bits,signed", [(32, True), (8, False)])
def test_count_store_lemma_is_proved_by_induction(bits, signed):
    lemma = spec.lemmas(spec.family(bits, signed))["count_store"]
    assert lemma.prove(), lemma.failed


def _bubble(source=None):
    d = json.loads((LOOPS / "reference" / "contracts.json").read_text())
    d["functions"]["bubble"]["obligations"] = [PERM]
    return _summary(LOOPS, d, "bubble", source=source)


def test_bubble_sort_permutes_for_every_length():
    _, r = _bubble()
    assert r.proved, r.reason
    assert "L1: a[0:n] is a permutation of its entry value" in r.invariant


def test_lost_element_is_not_proved_a_permutation():
    _, r = _bubble((LOOPS / "loops.c").read_text().replace("a[j + 1] = t;", ""))
    assert not r.obligations

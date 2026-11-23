"""Unbounded summaries for loops in sequence, nested loops and callers of looping functions;
multisets as `Sorted(s)` (plan M2b). Fixture: projects/loops."""
import copy
import json
from pathlib import Path

from semadapt.cfront import parse_c
from semadapt.checks import Context, _summary, run_checks
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project
from semadapt.syntax import parse_term, print_term

LOOPS = Path(__file__).resolve().parent.parent / "projects" / "loops"
REF = json.loads((LOOPS / "reference" / "contracts.json").read_text())
SRC = (LOOPS / "loops.c").read_text()


def setup(edit=None, source=None):
    d = copy.deepcopy(REF)
    if edit:
        edit(d["functions"])
    p = load_project(LOOPS)
    if source is not None:
        p.program = parse_c(source)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(d), "test") == []
    return p, st


def summary(name, **kw):
    p, st = setup(**kw)
    return _summary(Context(p, st), name)


def test_loops_in_sequence_continue_the_accumulator():
    r = summary("sum2")
    assert r.proved
    assert "L0: t = Sum(a[0:i]) as 32 bits" in r.invariant
    assert "L1: t = t@entry + Sum(b[j@entry:j]) as 32 bits" in r.invariant


def test_nested_loops_find_the_guard_bound():
    r = summary("bubble")
    assert r.proved and "L1: j < n - i" in r.invariant and "L0: i <= n" in r.invariant


def test_caller_is_proved_from_the_callee_summary():
    assert summary("sum_both").proved


def test_caller_relies_only_on_what_the_callee_summary_says():
    def weaken(fs):
        fs["sum_bytes"]["obligations"] = []         # callee summary proved, but says nothing
    r = summary("sum_both", edit=weaken)
    assert not r.obligations


def test_caller_of_an_unproved_callee_is_not_proved():
    bad = SRC.replace("total += data[i];", "total += data[i]; if (i == 7) total = 0;")
    r = summary("sum_both", source=bad)
    assert not r.proved and "sum_bytes" in r.reason


def test_statuses_sequence_and_caller_are_verified():
    p, st = setup()
    fs = {(f.check, f.subject): f for f in run_checks(p, st)}
    assert fs[("B", "sum2")].proved and fs[("D", "sum2")].proved
    # proved through sum_bytes' summary: by the product (M7, the callee summarized) or the summary route
    assert fs[("B", "sum_both")].proved and ("from the summary" in fs[("B", "sum_both")].detail
                                             or "product program" in fs[("B", "sum_both")].detail)
    assert st.functions["sum2"].mapping_status == "certified"
    assert st.functions["sum_both"].mapping_status == "certified"


def _bubble(obligations, source=None):
    def edit(fs):
        fs["bubble"]["obligations"] = obligations
    p, st = setup(edit, source)
    return {(f.check, f.subject): f for f in run_checks(p, st, "A")}, st


SORTS = "Post(Slice(a, n)) == Sorted(Pre(Slice(a, n)))"


def test_sorting_spec_holds_within_the_bound_and_wrong_sorts_are_refuted():
    _, st = _bubble([SORTS])
    assert st.functions["bubble"].mapping_status == "validated"
    for bug in (("a[j] > a[j + 1]", "a[j] < a[j + 1]"), ("if (a[j] > a[j + 1])", "if (0)")):
        _, st = _bubble([SORTS], SRC.replace(*bug))
        assert st.functions["bubble"].mapping_status == "falsified", bug


def test_lost_element_violates_the_permutation_obligation():
    _, st = _bubble(["Sorted(Post(Slice(a, n))) == Sorted(Pre(Slice(a, n)))"], SRC.replace("a[j + 1] = t;", ""))
    assert st.functions["bubble"].mapping_status == "falsified"


def test_off_by_one_inner_bound_is_undefined_behaviour():
    fs, _ = _bubble([], SRC.replace("j + 1 < n - i", "j < n - i"))
    assert any(not f.ok and "out-of-bounds" in f.detail for f in fs.values())


def test_sorted_round_trips():
    t = "Sorted(Post(Slice(a, n))) == Sorted(Pre(Slice(a, n)))"
    assert print_term(parse_term(t)) == t

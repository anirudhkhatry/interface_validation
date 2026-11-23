"""The explicit product IR (plan M7): alignment at loop heads, asynchronous steps, relational
Houdini, printed products. Fixture: projects/products (plus bubble in projects/loops)."""
from pathlib import Path

import z3

from semadapt import checks, product, product_ir
from semadapt.checks import Context, TermEval, _alpha_u, _beta_u, _eqs, _opaque
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project

ROOT = Path(__file__).resolve().parent.parent / "projects"


def context(project):
    p = load_project(ROOT / project)
    st = init_state(p)
    assert apply_proposal(st, (ROOT / project / "reference" / "contracts.json").read_text(), "test") == []
    return Context(p, st)


def check_b(project, name):
    """Check B for one function through the real pipeline (bounded, then unbounded attempts)."""
    cx = context(project)
    return checks._timed("B", name, [name], lambda: checks._b_one(cx, name, cx.contracts[name]))


def obligation_b(cx, name):
    """(in1, in2, pre, post, base1, base2) of check B, over unbounded inputs."""
    m, fn = cx.contracts[name], cx.prog[name]
    in1, in2 = product.unbounded_inputs(fn, "u1."), product.unbounded_inputs(fn, "u2.")
    ev1, ev2 = TermEval(in1, None), TermEval(in2, None)
    dom = lambda ev: z3.And([ev.pred(d, "pre") for d in m.domain] or [z3.BoolVal(True)])
    pre = _eqs([v for v in _alpha_u(cx, m, name, ev1) if not _opaque(v)],
               [v for v in _alpha_u(cx, m, name, ev2) if not _opaque(v)], None)
    post = lambda o1, o2: _eqs(_beta_u(cx, m, in1, o1), _beta_u(cx, m, in2, o2), None)
    return in1, in2, pre, post, dom(ev1), dom(ev2)


def build(project, name):
    cx = context(project)
    in1, in2, _, _, b1, b2 = obligation_b(cx, name)
    return product_ir.build_product(cx.prog, name, in1, in2, b1, b2, cx.loop_cap)


EXPECTED = """\
product skip_then_sum
  loop L0: while (i < n)  head [i, mem:a]  schedule lockstep
  loop L1: for (j < n)  head [j, s, mem:a]  schedule lockstep
  point (entry, entry)
    both       ₁#0 ₂#0 -> L0
  point (L0, L0)
    both       ₁#1 ₂#1 -> L0
    left       ₁#1 ₂#2 -> L0
    right      ₁#2 ₂#1 -> L0
    both       ₁#2 ₂#2 -> L1
  point (L0/L1, L0/L1)
    both       ₁#3 ₂#3 -> L1
    left       ₁#3 ₂#4 -> L1
    right      ₁#4 ₂#3 -> L1
    exit       ₁#4 ₂#4 -> ret
  copy ₁
    ₁#0 entry -> arrive(L0)
    ₁#1 L0 -> back(L0)
    ₁#2 L0 -> arrive(L1)
    ₁#3 L0/L1 -> back(L1)
    ₁#4 L0/L1 -> ret
  copy ₂
    ₂#0 entry -> arrive(L0)
    ₂#1 L0 -> back(L0)
    ₂#2 L0 -> arrive(L1)
    ₂#3 L0/L1 -> back(L1)
    ₂#4 L0/L1 -> ret"""


def test_printed_product_is_stable():
    p = build("products", "skip_then_sum")
    assert product_ir.print_product(p, conditions=False) == EXPECTED
    full = product_ir.print_product(p)
    assert "₁#1 L0 -> back(L0)  when Not(ULE(u1.n, c1.h0!i))" in full
    assert product_ir.print_product(build("products", "skip_then_sum")) == full   # rebuilt: same text


def test_misaligned_first_loop_is_proved_by_waiting():
    """alpha erases k, which sets the first loop's trip count n - k: one copy iterates alone."""
    f = check_b("products", "skip_then_sum")
    assert f.verdict == "valid" and f.proved
    assert "iterates alone" in f.detail


def test_catch_up_schedule_aligns_different_starts():
    f = check_b("products", "sum_from")
    assert f.proved and "catch-up on i" in f.detail
    assert "L0: i₁ = i₂ ⇒ s₁ = s₂" in f.detail


def test_misaligned_and_false_beyond_the_bound_stays_unknown():
    """late(n, k) = 1 iff n - k > 8: B is false (n = 9: k = 0 vs k = 9), but every counterexample
    needs more loop iterations than bounded checking unrolls. The product must not prove it."""
    f = check_b("products", "late")
    assert f.verdict == "valid" and not f.proved and not f.exhaustive


def test_unrelated_runs_with_a_false_post_are_not_proved():
    """D-style pre (true) with an obligation that is false: the async product finds no proof."""
    cx = context("products")
    in1, in2, _, post, b1, b2 = obligation_b(cx, "skip_then_sum")
    r = product_ir.prove(cx.prog, "skip_then_sum", in1, in2, z3.BoolVal(True), post, b1, b2, cx.loop_cap)
    assert not r.proved and "postcondition" in r.reason


def test_loops_in_sequence_are_proved_relationally():
    f = check_b("products", "copy_double")
    assert f.proved and "L1: dst₁[0:n₁] = dst₂[0:n₁]" in f.detail


def test_nested_loops_are_proved_relationally():
    f = check_b("products", "rank_prefix")
    assert f.proved and "L1: c₁ = c₂" in f.detail
    g = check_b("loops", "bubble")
    assert g.proved and "L1: a₁[0:n₁] = a₂[0:n₁]" in g.detail


def test_looping_callee_through_its_summary_is_deterministic():
    f = check_b("products", "width")
    assert f.proved


def test_misaligned_exits_are_edges_of_the_product():
    """A copy leaving the outer loop while the other enters the inner one is a misalignment edge
    (no off-diagonal product points): its VC must be refuted by the invariant, else unknown."""
    p = build("loops", "bubble")
    mis = [e for e in p.edges if e.kind == "misaligned"]
    assert {(e.s1.target(), e.s2.target()) for e in mis} == {("arrive(L1)", "ret"), ("ret", "arrive(L1)")}
    cx = context("loops")
    in1, in2, _, post, b1, b2 = obligation_b(cx, "bubble")
    r = product_ir.prove(cx.prog, "bubble", in1, in2, z3.BoolVal(True), post, b1, b2, cx.loop_cap)
    assert not r.proved


def test_sequential_composition_needs_no_alignment():
    """D-entry of nested loops: unrelated runs, observations determined by beta and frames."""
    cx = context("loops")
    m = cx.contracts["bubble"]
    in1, in2, _, _, b1, b2 = obligation_b(cx, "bubble")
    sh1, sh2 = checks._InputsSide(in1), checks._InputsSide(in2)
    post = lambda o1, o2: z3.Implies(_eqs(_beta_u(cx, m, in1, o1), _beta_u(cx, m, in2, o2), None),
                                     checks._obs_eq(cx, sh1, o1, sh2, o2, ["a"], N=None))
    r = product_ir.prove(cx.prog, "bubble", in1, in2, z3.BoolVal(True), post, b1, b2, cx.loop_cap)
    assert r.proved and r.alignment.startswith("sequential")
    assert "L0: a[n:] unchanged [₁]" in r.invariant

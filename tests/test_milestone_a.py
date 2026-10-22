"""Milestone A: the DSL represents all four examples; Pre/Post and frame conditions work;
the type checker rejects invalid compositions."""
from pathlib import Path

import pytest

from semadapt import dsl
from semadapt.checker import Problem
from semadapt.cfront import parse_c
from semadapt.dsl import (AdapterTypeError, Closure, Deref, If, NoneT, OptionIf, Post, Pre, Return,
                          Slice, SliceMut, SomeT, Var, VecView, lit, ne0, typecheck_adapter)
from semadapt.examples import EXAMPLES, EXAMPLES_DIR, hand_adapter, load_problem
from semadapt.rustfront import parse_rust


@pytest.mark.parametrize("name", EXAMPLES)
def test_hand_adapter_typechecks_and_verifies(name):
    p = load_problem(name)
    m = hand_adapter(name)
    typecheck_adapter(m, p.csig, p.rsig)
    r = p.check(m)
    assert r.ok, str(r.cex)
    assert r.warnings == []


@pytest.mark.parametrize("name,bug", [(n, b.name) for n in EXAMPLES
                                      for b in sorted((EXAMPLES_DIR / n / "bugs").glob("*.rs"))])
def test_hand_adapter_exposes_seeded_bug(name, bug):
    p = load_problem(name, rust=f"bugs/{bug}")
    r = p.check(hand_adapter(name))
    assert not r.ok
    assert r.cex.kind in ("mismatch", "rust-panic")


FIND_FIRST_CLOBBERS = """
//@ requires valid(a, n)
//@ requires valid(pos, 1)
int find_first(const int *a, size_t n, int target, size_t *pos) {
    *pos = 0;
    for (size_t i = 0; i < n; ++i) {
        if (a[i] == target) { *pos = i; return 1; }
    }
    return 0;
}
"""


def test_frame_condition_detects_clobbered_out_param():
    rust = parse_rust((EXAMPLES_DIR / "find_first" / "target.rs").read_text())
    p = Problem(parse_c(FIND_FIRST_CLOBBERS), "find_first", rust, N=3)
    r = p.check(hand_adapter("find_first"))
    assert not r.ok and r.cex.kind == "obligation"
    # the counterexample is a failing search whose pre-state *pos was non-zero
    assert r.cex.details["C return"] == 0
    assert r.cex.details["C inputs"]["pos"][0] != 0


def test_pre_and_post_differ_on_transition():
    """gamma can distinguish pre- and post-state of the same location."""
    p = load_problem("find_first")
    m = hand_adapter("find_first").replace(gamma_ret=If(ne0(Return()), SomeT(Pre(Deref(Var("pos")))), NoneT()))
    typecheck_adapter(m, p.csig, p.rsig)
    r = p.check(m)
    assert not r.ok and r.cex.kind == "mismatch"


def test_domain_with_undefined_behaviour_is_reported():
    p = load_problem("find_first")
    m = hand_adapter("find_first").replace(domain=[dsl.ValidRegion(Var("pos"), lit(1))])
    r = p.check(m)
    assert not r.ok and r.cex.kind == "alpha-invalid"
    p2 = load_problem("find_first")
    m2 = hand_adapter("find_first")
    r2 = p2.check(m2.replace(domain=[dsl.ValidRegion(Var("a"), Var("n"))]))
    assert any("undefined behaviour" in w for w in r2.warnings)


# --------------------------------------------------------- type checker


def _sigs(name):
    p = load_problem(name)
    return p.csig, p.rsig


BAD = [
    ("find_first", dict(alpha={"a": Slice(Var("n"), Var("a")), "target": Var("target")}), "pointer"),
    ("find_first", dict(alpha={"a": Slice(Var("pos"), Var("n")), "target": Var("target")}), "type"),
    ("find_first", dict(alpha={"a": SliceMut(Var("a"), Var("n")), "target": Var("target")}), "const"),
    ("find_first", dict(alpha={"a": Slice(Var("a"), Var("n")), "target": Return()}), "Return"),
    ("find_first", dict(gamma_ret=If(ne0(Return()), SomeT(Deref(Var("pos"))), NoneT())), "Pre"),
    ("find_first", dict(gamma_ret=Return()), "Rust returns"),
    ("find_first", dict(alpha={"a": Slice(Var("a"), Var("n"))}), "exactly"),
    ("find_first", dict(obligations=[dsl.Frame(Post(Deref(Var("pos"))))]), "Pre/Post"),
    ("append", dict(alpha={"a": VecView(Var("a"), Var("cap")), "value": Var("value")}), "mutable C memory"),
    ("append", dict(gamma_post={}), "&mut"),
    ("apply", dict(alpha={"a": Slice(Var("a"), Var("n")), "f": Closure(Var("f"), Var("ctx"))}), "Rust expects &mut"),
    ("apply", dict(alpha={"a": SliceMut(Var("a"), Var("n")), "f": Closure(Var("ctx"), Var("f"))}), "function pointer"),
    ("clamp_upper", dict(alpha={"x": Var("x"), "limit": OptionIf(Var("has_limit"), Var("limit"))}), "predicate"),
    ("clamp_upper", dict(alpha={"x": Var("x"), "limit": Var("limit")}), "Option"),
]


@pytest.mark.parametrize("name,change,msg", BAD)
def test_type_checker_rejects(name, change, msg):
    csig, rsig = _sigs(name)
    bad = hand_adapter(name).replace(**change)
    with pytest.raises(AdapterTypeError, match=msg):
        typecheck_adapter(bad, csig, rsig)

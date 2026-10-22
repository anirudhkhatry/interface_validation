"""Milestone E benchmark: Tier-1 C->Rust migration pairs with ground-truth adapters.

Every pair lives in `<base>/<name>/{source.c, target.rs, bugs/*.rs}`; the four plan
examples (in `examples/`) are exposed through the same API so evaluation can iterate
over `ALL`. `META[name]` records the idioms covered and the seeded bugs.
"""
from __future__ import annotations

from pathlib import Path

from . import dsl
from .checker import Problem
from .dsl import (Adapter, Arith, Cast, Cmp, Deref, ErrT, Frame, If, Implies, NoneT, NonNull, OkT,
                  OptionIf, Post, Range, Return, Slice, SliceMut, SomeT, Tuple, Unit, ValidRegion,
                  Var, VecView, eq, lit, ne0)
from .examples import EXAMPLES, EXAMPLES_DIR, ROOT, hand_adapter, load_problem
from .types import R_USIZE

BENCH_DIR = ROOT / "benchmarks"
BENCHMARKS = ["sum", "find_last", "get_or", "to_digit", "min_max", "sum_range", "scale",
              "count_less", "pop_back", "clamp_lower", "contains"]
ALL = EXAMPLES + BENCHMARKS

# Tier-1 family labels (plan section 9)
PTR_LEN = "pointer+length -> slice"
STATUS_OUT = "status + out-param -> Option/Result/tuple"
FLAG = "flag + payload -> Option"
CAST = "integer/sign/width cast"
SENTINEL = "sentinel/NULL -> Option"
VEC = "pointer + length + capacity -> Vec"
SUBRANGE = "subrange -> Range/subslice"

META = {
    "find_first": {"idioms": [PTR_LEN, STATUS_OUT], "bugs": [
        "bugs/drops_last.rs",
        "bugs/off_by_one.rs"]},
    "append": {"idioms": [VEC], "bugs": [
        "bugs/pushes_twice.rs"]},
    "apply": {"idioms": [PTR_LEN, "function pointer + context -> closure (Tier 3)"], "bugs": [
        "bugs/skips_first.rs"]},
    "clamp_upper": {"idioms": [FLAG], "bugs": [
        "bugs/ignores_limit.rs"]},
    "sum": {"idioms": [PTR_LEN, CAST], "bugs": [
        "bugs/skips_first.rs"]},
    "find_last": {"idioms": [PTR_LEN, SENTINEL, CAST], "bugs": [
        "bugs/first_match.rs",
        "bugs/off_by_one.rs"]},
    "get_or": {"idioms": [SENTINEL], "bugs": [
        "bugs/ignores_value.rs"]},
    "to_digit": {"idioms": [STATUS_OUT, CAST], "bugs": [
        "bugs/accepts_colon.rs"]},
    "min_max": {"idioms": [PTR_LEN, STATUS_OUT], "bugs": [
        "bugs/swapped.rs"]},
    "sum_range": {"idioms": [PTR_LEN, SUBRANGE, CAST], "bugs": [
        "bugs/excludes_last.rs"]},
    "scale": {"idioms": [PTR_LEN], "bugs": [
        "bugs/skips_last.rs"]},
    "count_less": {"idioms": [PTR_LEN], "bugs": [
        "bugs/less_equal.rs"]},
    "pop_back": {"idioms": [VEC, STATUS_OUT], "bugs": [
        "bugs/no_shrink.rs"]},
    "clamp_lower": {"idioms": [FLAG], "bugs": [
        "bugs/wrong_direction.rs"]},
    "contains": {"idioms": [PTR_LEN, "status return -> bool"], "bugs": [
        "bugs/skips_first.rs"]},
}


def base_dir(name: str) -> Path:
    return EXAMPLES_DIR if name in EXAMPLES else BENCH_DIR


def load_benchmark(name: str, rust: str = "target.rs", N: int = 3) -> Problem:
    return load_problem(name, rust=rust, N=N, base=base_dir(name))


def bugs(name: str) -> list[str]:
    """Relative paths (usable as `rust=`) of the seeded buggy Rust variants."""
    return [f"bugs/{p.name}" for p in sorted((base_dir(name) / name / "bugs").glob("*.rs"))]


def ground_truth(name: str) -> Adapter:
    if name in EXAMPLES:
        return hand_adapter(name)
    a, n = Var("a"), Var("n")
    if name == "sum":
        return Adapter(domain=[ValidRegion(a, n)], alpha={"a": Slice(a, n)}, gamma_ret=Return(),
                       obligations=[Frame(Slice(a, n))])
    if name == "find_last":
        return Adapter(domain=[ValidRegion(a, n)], alpha={"a": Slice(a, n), "target": Var("target")},
                       gamma_ret=If(eq(Return(), lit(-1)), NoneT(), SomeT(Cast(Return(), R_USIZE))),
                       obligations=[Frame(Slice(a, n))])
    if name == "get_or":
        p = Var("p")
        return Adapter(domain=[dsl.Or((dsl.Not(NonNull(p)), ValidRegion(p, lit(1))))],
                       alpha={"p": OptionIf(NonNull(p), Deref(p)), "dflt": Var("dflt")},
                       gamma_ret=Return())
    if name == "to_digit":
        out = Var("out")
        return Adapter(domain=[ValidRegion(out, lit(1))], alpha={"c": Var("c")},
                       gamma_ret=If(eq(Return(), lit(0)), OkT(Post(Deref(out))), ErrT(Return())),
                       obligations=[Implies(Cmp("!=", Return(), lit(0)), Frame(Deref(out)))])
    if name == "min_max":
        mn, mx = Var("mn"), Var("mx")
        return Adapter(domain=[ValidRegion(a, n), Cmp(">=", n, lit(1)), ValidRegion(mn, lit(1)), ValidRegion(mx, lit(1))],
                       alpha={"a": Slice(a, n)},
                       gamma_ret=Tuple((Post(Deref(mn)), Post(Deref(mx)))),
                       obligations=[Frame(Slice(a, n))])
    if name == "sum_range":
        lo, hi = Var("lo"), Var("hi")
        return Adapter(domain=[ValidRegion(a, n), Cmp("<=", lo, hi), Cmp("<=", hi, n)],
                       alpha={"a": Slice(a, n), "r": Range(lo, hi)}, gamma_ret=Return(),
                       obligations=[Frame(Slice(a, n))])
    if name == "scale":
        return Adapter(domain=[ValidRegion(a, n)], alpha={"a": SliceMut(a, n), "k": Var("k")},
                       gamma_ret=Unit(), gamma_post={"a": Post(SliceMut(a, n))})
    if name == "count_less":
        return Adapter(domain=[ValidRegion(a, n)], alpha={"a": Slice(a, n), "t": Var("t")},
                       gamma_ret=Return(), obligations=[Frame(Slice(a, n))])
    if name == "pop_back":
        length, out = Var("len"), Var("out")
        view = VecView(a, Deref(length))
        return Adapter(domain=[ValidRegion(length, lit(1)), ValidRegion(out, lit(1)), ValidRegion(a, Deref(length))],
                       alpha={"a": view},
                       gamma_ret=If(ne0(Return()), SomeT(Post(Deref(out))), NoneT()),
                       gamma_post={"a": Post(view)},
                       obligations=[Implies(eq(Return(), lit(0)), Frame(Deref(out)))])
    if name == "clamp_lower":
        return Adapter(domain=[], alpha={"x": Var("x"), "bound": OptionIf(ne0("has_bound"), Var("bound"))},
                       gamma_ret=Return())
    if name == "contains":
        return Adapter(domain=[ValidRegion(a, n)], alpha={"a": Slice(a, n), "t": Var("t")},
                       gamma_ret=ne0(Return()), obligations=[Frame(Slice(a, n))])
    raise KeyError(name)

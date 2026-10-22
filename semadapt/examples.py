"""Four motivating C->Rust examples (status+out-param, buffer+len+cap, fn ptr+context, flag+payload) with hand-specified adapters."""
from __future__ import annotations

from pathlib import Path

from . import dsl
from .checker import Problem
from .cfront import parse_c
from .dsl import (Adapter, Closure, Deref, Frame, If, Implies, NoneT, OptionIf, Post, Return,
                  Slice, SliceMut, SomeT, Unit, ValidCapacity, ValidRegion, Var, VecView, eq, lit,
                  ne0)
from .rustfront import parse_rust

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = ROOT / "examples"
EXAMPLES = ["find_first", "append", "apply", "clamp_upper"]


def load_problem(name: str, rust: str = "target.rs", N: int = 3, base: Path = EXAMPLES_DIR) -> Problem:
    d = base / name
    cprog = parse_c((d / "source.c").read_text())
    rprog = parse_rust((d / rust).read_text())
    return Problem(cprog, name, rprog, name, N=N)


def hand_adapter(name: str) -> Adapter:
    a, n, pos = Var("a"), Var("n"), Var("pos")
    if name == "find_first":
        # alpha(a,n,target,pos) = (Slice(a,n), target); pos is not a Rust input.
        # gamma = Some(post(*pos)) if ret != 0, None if ret == 0 and *pos unchanged.
        return Adapter(
            domain=[ValidRegion(a, n), ValidRegion(pos, lit(1))],
            alpha={"a": Slice(a, n), "target": Var("target")},
            gamma_ret=If(ne0(Return()), SomeT(Post(Deref(pos))), NoneT()),
            obligations=[Implies(eq(Return(), lit(0)), Frame(Deref(pos))),
                         Frame(Slice(a, n))],
        )
    if name == "append":
        length, cap = Var("len"), Var("cap")
        view = VecView(a, Deref(length), cap)
        # D: *len < cap && storage(a, cap); cap becomes representation metadata.
        return Adapter(
            domain=[ValidRegion(length, lit(1)), dsl.Cmp("<", Deref(length), cap), ValidCapacity(a, cap)],
            alpha={"a": view, "value": Var("value")},
            gamma_ret=Unit(),
            gamma_post={"a": Post(view)},
        )
    if name == "apply":
        return Adapter(
            domain=[ValidRegion(a, n)],
            alpha={"a": SliceMut(a, n), "f": Closure(Var("f"), Var("ctx"))},
            gamma_ret=Unit(),
            gamma_post={"a": Post(SliceMut(a, n))},
        )
    if name == "clamp_upper":
        return Adapter(
            domain=[],
            alpha={"x": Var("x"), "limit": OptionIf(ne0("has_limit"), Var("limit"))},
            gamma_ret=Return(),
        )
    raise KeyError(name)

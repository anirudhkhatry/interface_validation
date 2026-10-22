"""Counterfactual source-test generation: tests from small mutations of a contract.

Given an intended adapter M, build nearby counterfactual adapters M~ by small mutations
(e.g. `Slice(a, n)` -> `Slice(a, n - 1)`). When the mutation is a source-domain
perturbation, alpha~ = alpha o delta, we solve a source/source relational problem

    D(x) and D(delta(x)) and Obs(x) != Obs(delta(x)),   Obs(x) = gamma(x, F_C(x))

using only the C function, so the resulting test distinguishes the intended migration
from the counterfactual one *by source behaviour*. Gamma mutations need no delta: we
look for x in D with gamma(x, F_C(x)) != gamma~(x, F_C(x)). The tests are then
transported to Rust through the original M (see transport.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import z3

from . import dsl
from .cfront import CInputs, run_c
from .checker import Problem
from .dsl import (Adapter, Arith, Cmp, Deref, If, NonNull, NoneT, Not, OptionIf, Range, Post, Pre, Prefix, Slice,
                  SliceMut, Tuple, Var, VecView, lit, pretty, substitute)
from .engine import explore
from .semantics import TermEval
from .types import CInt
from .values import IntV, PtrV, SeqV, convert_int, u64, val_eq


@dataclass
class Delta:
    """A source-domain perturbation: each target (Var(x) or Deref(Var(p))) gets a new value."""
    desc: str
    assign: list  # [(target Term, fn(TermEval) -> value)]
    guard: object = None  # fn(TermEval) -> z3 Bool: the perturbation must not wrap around


@dataclass
class Mutation:
    desc: str
    kind: str                 # 'alpha' | 'gamma'
    component: str
    mutant: Adapter
    delta: Delta | None = None


@dataclass
class SourceTest:
    model: object
    mutation: str
    method: str               # 'relational' | 'gamma' | 'input-distinguishing'
    inputs: dict = field(default_factory=dict)

    def __str__(self):
        return f"[{self.method}] kills `{self.mutation}`: {self.inputs}"


# ------------------------------------------------------------- mutations


def _neg(p):
    if isinstance(p, Cmp) and p.op in ("==", "!="):
        return Cmp("!=" if p.op == "==" else "==", p.a, p.b)
    if isinstance(p, Not):
        return p.p
    return Not(p)


def _local(t) -> list:
    out = []
    if isinstance(t, (Slice, SliceMut, Prefix)):
        for op in "-+":
            out.append((type(t)(t.p, Arith(op, t.n, lit(1))), f"{pretty(t)} -> length {op} 1"))
    elif isinstance(t, VecView):
        for op in "-+":
            out.append((VecView(t.p, Arith(op, t.len, lit(1)), t.cap), f"{pretty(t)} -> length {op} 1"))
    elif isinstance(t, OptionIf):
        out.append((OptionIf(_neg(t.p), t.e), f"{pretty(t)} -> negated guard"))
        out.append((NoneT(), f"{pretty(t)} -> always None"))
    elif isinstance(t, Range):
        for op in "-+":
            out.append((Range(t.lo, Arith(op, t.hi, lit(1))), f"{pretty(t)} -> upper bound {op} 1"))
            out.append((Range(Arith(op, t.lo, lit(1)), t.hi), f"{pretty(t)} -> lower bound {op} 1"))
    elif isinstance(t, If):
        out.append((If(_neg(t.p), t.a, t.b), f"{pretty(t)} -> negated condition"))
        out.append((t.a, f"{pretty(t)} -> always {pretty(t.a)}"))
        out.append((t.b, f"{pretty(t)} -> always {pretty(t.b)}"))
    elif isinstance(t, Post):
        out.append((Pre(t.e), f"{pretty(t)} -> {pretty(Pre(t.e))}"))
    elif isinstance(t, Tuple) and len(t.items) == 2 and t.items[0] != t.items[1]:
        out.append((Tuple((t.items[1], t.items[0])), f"{pretty(t)} -> swapped"))
    return out


def _rewrites(t) -> list:
    """All single-point rewrites of `t` (not descending into predicates)."""
    out = list(_local(t))
    if isinstance(t, dsl.Pred) or not isinstance(t, dsl.Term):
        return out
    for k, v in t.__dict__.items():
        if isinstance(v, dsl.Term) and not isinstance(v, dsl.Pred):
            for nv, desc in _rewrites(v):
                out.append((type(t)(**{**t.__dict__, k: nv}), desc))
    return out


def mutations(problem: Problem, adapter: Adapter) -> list[Mutation]:
    out = []
    cparams = dict(problem.csig.params)
    mut_params = set(problem.rsig.mut_params())

    def with_alpha(name, term):
        alpha = dict(adapter.alpha)
        alpha[name] = term
        gpost = dict(adapter.gamma_post)
        if name in mut_params and gpost.get(name) == Post(adapter.alpha[name]):
            gpost[name] = Post(term)
        return adapter.replace(alpha=alpha, gamma_post=gpost)

    for name, term in adapter.alpha.items():
        rws = _rewrites(term)
        if isinstance(term, Var) and isinstance(cparams.get(term.name), CInt):
            rws += [(Arith(op, term, lit(1)), f"{pretty(term)} -> {pretty(term)} {op} 1") for op in "+-"]
        for nt, desc in rws:
            m = with_alpha(name, nt)
            out.append(Mutation(f"alpha.{name}: {desc}", "alpha", f"alpha.{name}", m, derive_delta(adapter, m)))
    for nt, desc in _rewrites(adapter.gamma_ret):
        out.append(Mutation(f"gamma.ret: {desc}", "gamma", "gamma.ret", adapter.replace(gamma_ret=nt)))
    for name, term in adapter.gamma_post.items():
        for nt, desc in _rewrites(term):
            gpost = dict(adapter.gamma_post)
            gpost[name] = nt
            out.append(Mutation(f"gamma.post.{name}: {desc}", "gamma", f"gamma.post.{name}",
                                adapter.replace(gamma_post=gpost)))
    return out


# --------------------------------------------------------------- delta


def derive_delta(adapter: Adapter, mutant: Adapter) -> Delta | None:
    """Find delta with alpha~ = alpha o delta (checked syntactically), if one exists."""
    changed = [k for k in adapter.alpha if adapter.alpha[k] != mutant.alpha[k]]
    if len(changed) != 1:
        return None
    k = changed[0]
    new = mutant.alpha[k]
    # x |-> x op 1   or   *p |-> *p op 1  (memory perturbation)
    for sub in dsl.subterms(new):
        if isinstance(sub, Arith) and sub.b == lit(1) and (
                isinstance(sub.a, Var) or (isinstance(sub.a, Deref) and isinstance(sub.a.e, Var))):
            mapping = {sub.a: sub}
            if all(substitute(adapter.alpha[j], mapping) == mutant.alpha[j] for j in adapter.alpha):
                def no_wrap(ev, e=sub):
                    v = ev.ev(e.a, "pre")
                    one = z3.BitVecVal(1, v.bits)
                    if e.op == "+":
                        return z3.BVAddNoOverflow(v.term, one, v.signed)
                    return z3.BVSubNoUnderflow(v.term, one, True) if v.signed else z3.UGE(v.term, one)
                return Delta(f"{pretty(sub.a)} |-> {pretty(sub)}",
                             [(sub.a, lambda ev, e=sub: ev.ev(e, "pre"))], no_wrap)
    old = adapter.alpha[k]
    # always None: falsify the guard in the source, e.g. p |-> NULL or f |-> 0
    if isinstance(old, OptionIf) and isinstance(new, NoneT):
        g = old.p
        # the guard variable may not occur in any other alpha component
        uses = lambda v: sum(1 for kk, j in adapter.alpha.items() if kk != k for s in dsl.subterms(j) if s == v) + 1
        if isinstance(g, NonNull) and isinstance(g.e, Var) and uses(g.e) == 1:
            def null(ev, v=g.e):
                p = ev.ev(v, "pre")
                return PtrV(p.region, p.off, z3.BoolVal(True), p.elem, p.const)
            return Delta(f"{g.e.name} |-> NULL", [(g.e, null)])
        if isinstance(g, Cmp) and isinstance(g.a, Var) and g.b == lit(0) and g.op in ("!=", "==") and uses(g.a) == 1:
            k0 = 0 if g.op == "!=" else 1
            def falsify(ev, f=g.a, k0=k0):
                v = ev.ev(f, "pre")
                return IntV(z3.BitVecVal(k0, v.bits), v.bits, v.signed)
            return Delta(f"{g.a.name} |-> {k0}", [(g.a, falsify)])
    # flag flip: OptionIf(f op 0, e) -> OptionIf(negated, e), f used nowhere else in alpha
    if isinstance(old, OptionIf) and isinstance(new, OptionIf) and new.e == old.e and new.p == _neg(old.p) \
            and isinstance(old.p, Cmp) and isinstance(old.p.a, Var) and old.p.b == lit(0):
        f = old.p.a
        uses = sum(1 for j in adapter.alpha.values() for s in dsl.subterms(j) if s == f)
        if uses == 1:
            def flip(ev, f=f):
                v = ev.ev(f, "pre")
                one, zero = z3.BitVecVal(1, v.bits), z3.BitVecVal(0, v.bits)
                return IntV(z3.If(v.term == 0, one, zero), v.bits, v.signed)
            return Delta(f"{f.name} |-> ({f.name} == 0 ? 1 : 0)", [(f, flip)])
    return None


def apply_delta(problem: Problem, delta: Delta) -> CInputs:
    inp = problem.inputs
    ev = TermEval(inp, problem.N)
    args, mem = dict(inp.args), dict(inp.mem)
    for target, fn in delta.assign:
        v = fn(ev)
        if isinstance(target, Var) and isinstance(v, PtrV):
            args[target.name] = v
        elif isinstance(target, Var):
            old = args[target.name]
            args[target.name] = convert_int(v, old.bits, old.signed)
        else:
            p = args[target.e.name]
            v = convert_int(v, p.elem.bits, p.elem.signed)
            mem[target.e.name] = z3.Store(mem[target.e.name], p.off, v.term)
    return CInputs(inp.fn, args, mem, inp.regions, inp.bounds, inp.tag)


# ------------------------------------------------------------- solving


def _strong_neq(a, b, N):
    """A stronger difference (every element differs) used first, to get more telling tests."""
    if isinstance(a, SeqV) and isinstance(b, SeqV):
        cs = [a.len == b.len, a.len != 0]
        cs += [z3.Implies(z3.ULT(u64(i), a.len), a.at(u64(i)) != b.at(u64(i))) for i in range(N)]
        return z3.And(cs)
    return None


def _obs(inputs, problem, adapter, out):
    ev = TermEval(inputs, problem.N, post_mem=out.post, ret=out.value)
    return [ev.ev(adapter.gamma_ret, None)] + [ev.ev(t, None) for t in adapter.gamma_post.values()]


def _diff_formulas(o1, o2, N):
    weak = z3.Not(z3.And([val_eq(x, y, N) for x, y in zip(o1, o2)]))
    strong = [s for s in (_strong_neq(x, y, N) for x, y in zip(o1, o2)) if s is not None]
    return ([z3.Or(strong)] if strong else []) + [weak]


def _solve(base, pairs):
    """pairs: [(path-conds, [diff formulas strongest first])]; try strong diffs everywhere first."""
    s = z3.Then("simplify", "propagate-values", "solve-eqs", "smt").solver()  # see checks._solve
    s.add(*base)
    depth = max((len(d) for _, d in pairs), default=0)
    for level in range(depth):
        for conds, diffs in pairs:
            f = diffs[min(level, len(diffs) - 1)]
            s.push()
            s.add(*conds, f)
            if s.check() == z3.sat:
                m = s.model()
                s.pop()
                return m
            s.pop()
    return None


def relational_test(problem: Problem, adapter: Adapter, delta: Delta):
    """x with D(x), D(delta x) and Obs(x) != Obs(delta x)."""
    D = problem.domain(adapter.domain)
    dinp = apply_delta(problem, delta)
    dev = TermEval(dinp, problem.N)
    Dd = z3.And([dev.pred(p, "pre") for p in adapter.domain]) if adapter.domain else z3.BoolVal(True)
    if delta.guard is not None:
        Dd = z3.And(Dd, delta.guard(TermEval(problem.inputs, problem.N)))
    p1 = [p for p in problem.c_paths(D) if p.outcome.kind == "ret"]
    p2 = [p for p in explore(lambda ctx: run_c(problem.cprog, dinp, ctx), [D, Dd], loop_cap=problem.loop_cap,
                             merge=problem.merge)
          if p.outcome.kind == "ret"]
    pairs = []
    for a in p1:
        oa = _obs(problem.inputs, problem, adapter, a.outcome)
        for b in p2:
            ob = _obs(dinp, problem, adapter, b.outcome)
            pairs.append(([a.cond, b.cond], _diff_formulas(oa, ob, problem.N)))
    return _solve([D, Dd], pairs)


def gamma_test(problem: Problem, adapter: Adapter, mutant: Adapter):
    """x in D where gamma and gamma~ disagree on the C transition."""
    D = problem.domain(adapter.domain)
    pairs = []
    for p in problem.c_paths(D):
        if p.outcome.kind != "ret":
            continue
        o1 = _obs(problem.inputs, problem, adapter, p.outcome)
        o2 = _obs(problem.inputs, problem, mutant, p.outcome)
        pairs.append(([p.cond], _diff_formulas(o1, o2, problem.N)))
    return _solve([D], pairs)


def input_test(problem: Problem, adapter: Adapter, mutant: Adapter):
    """Fallback: x in D with alpha(x) != alpha~(x) (input-distinguishing only)."""
    D = problem.domain(adapter.domain)
    v1, _ = problem.alpha_values(adapter)
    v2, _ = problem.alpha_values(mutant)
    diffs = []
    for a, b in zip(v1, v2):
        try:
            diffs.append(z3.Not(val_eq(a, b, problem.N)))
        except TypeError:  # closures are not comparable
            continue
    if not diffs:
        return None
    return _solve([D], [([], [z3.Or(diffs)])])


def generate_tests(problem: Problem, adapter: Adapter) -> list[SourceTest]:
    """One source test per counterfactual mutation that can be distinguished."""
    tests = []
    for m in mutations(problem, adapter):
        if m.kind == "gamma":
            model, method = gamma_test(problem, adapter, m.mutant), "gamma"
        elif m.delta is not None:
            model, method = relational_test(problem, adapter, m.delta), "relational"
            if model is not None:
                m.desc += f"   [delta: {m.delta.desc}]"
        else:
            model, method = input_test(problem, adapter, m.mutant), "input-distinguishing"
        if model is None:
            continue
        if problem.run_c_on(model).outcome.kind != "ret":
            continue
        tests.append(SourceTest(model, m.desc, method, problem.describe_inputs(model)))
    return tests

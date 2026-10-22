"""Brute-force oracle for README-2's adequacy conditions (independent of semadapt.checks).

Instead of symbolic two-copy queries, enumerate (or sample) concrete source inputs over a
small *boundary-augmented* domain — small values, the integer literals of the program ±1,
and the extremes of unsigned types — run the C interpreter concretely, and look for
collisions directly:

  B  inputs with equal alpha but different beta
  C  producer outputs with equal beta_f but different alpha_g
  D  entry inputs with equal beta_E but different observations; and, per call site of a
     callee f in an entry point, replacement results of f with equal beta_f but different
     observations of the entry point

Only the C interpreter and the term evaluator are shared with the checks. The oracle is
complete only for its finite domain: a collision that needs values outside it is missed.
"""
from __future__ import annotations

import itertools
import json
import random
import sys
from pathlib import Path

import z3
from pycparser import c_ast

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from semadapt.cfront import CInputs, field_region, make_c_inputs, run_c  # noqa: E402
from semadapt.checks import _CutInterp, _call_sites, _target_param  # noqa: E402
from semadapt.engine import Outcome, run_concrete  # noqa: E402
from semadapt.semantics import TermEval  # noqa: E402
from semadapt.types import CInt, CPtr, CStruct, leaf_paths  # noqa: E402
from semadapt.values import IntV, StructV, concretize  # noqa: E402


def literals(prog) -> set:
    lits = set()

    class V(c_ast.NodeVisitor):
        def visit_Constant(self, n):
            try:
                lits.add(int(n.value.rstrip("uUlL"), 0))
            except ValueError:
                pass
    for fn in prog.functions.values():
        V().visit(fn.body)
    return lits


def value_pool(prog, bits: int, signed: bool) -> list:
    base = {-2, -1, 0, 1, 2}
    for k in literals(prog):
        base |= {k - 1, k, k + 1}
    if signed:
        lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
        vals = {v for v in base if lo <= v <= hi}
    else:
        m = (1 << bits) - 1
        vals = {v for v in base if 0 <= v <= m} | {m, m - 1}
    return sorted(vals)


class Leaves:
    """The scalar leaves of a function's symbolic inputs, so concrete assignments can be bound."""

    def __init__(self, prog, fn, N, tag):
        self.inputs = make_c_inputs(fn, N, tag)
        self.items = []   # (z3 term, pool)
        self.sizes = []   # (size term, max)
        for name, t in fn.params:
            v = self.inputs.args[name]
            if isinstance(t, CInt):
                self.items.append((v.term, value_pool(prog, t.bits, t.signed)))
            elif isinstance(t, CStruct):
                self._struct(prog, v)
            elif isinstance(t, CPtr) and isinstance(t.elem, (CInt, CStruct)):
                self.fixed = getattr(self, "fixed", []) + [v.null == False]  # noqa: E712
                size = self.inputs.regions[name].size if isinstance(t.elem, CInt) else \
                    self.inputs.regions[field_region(name, leaf_paths(t.elem)[0][0])].size
                self.sizes.append((size, N))
                leaves = [(name, t.elem)] if isinstance(t.elem, CInt) else \
                    [(field_region(name, p), lt) for p, lt in leaf_paths(t.elem)]
                for i in range(N):
                    for region, lt in leaves:
                        self.items.append((z3.Select(self.inputs.mem[region], i),
                                           value_pool(prog, lt.bits, lt.signed)))

    def _struct(self, prog, v):
        for f in v.fields.values():
            if isinstance(f, StructV):
                self._struct(prog, f)
            else:
                self.items.append((f.term, value_pool(prog, f.bits, f.signed)))

    def assignments(self, budget: int, rng: random.Random):
        pools = [p for _, p in self.items] + [list(range(m + 1)) for _, m in self.sizes]
        total = 1
        for p in pools:
            total *= len(p)
        if total <= budget:
            combos = itertools.product(*pools)
        else:
            combos = (tuple(rng.choice(p) for p in pools) for _ in range(budget))
        terms = [t for t, _ in self.items] + [s for s, _ in self.sizes]
        for combo in combos:
            yield [t == val for t, val in zip(terms, combo)] + list(getattr(self, "fixed", []))


def _model(*eq_lists):
    s = z3.Solver()
    for eqs in eq_lists:
        s.add(*eqs)
    if s.check() != z3.sat:
        return None
    return s.model()


def _key(v) -> str:
    return json.dumps(v, sort_keys=True, default=str)


def _c(v, model):
    try:
        return concretize(v, model)
    except TypeError:
        return type(v).__name__


class Oracle:
    def __init__(self, project, contracts: dict, sigs: dict, budget: int = 400, seed: int = 0):
        self.p = project
        self.prog = project.program
        self.N = project.N
        self.m = contracts
        self.sigs = sigs
        self.budget = budget
        self.rng = random.Random(seed)
        self._runs = {}

    def domain_runs(self, fname, tag=""):
        """[(model, inputs, outcome)] for in-domain inputs with a defined C outcome."""
        key = (fname, tag)
        if key in self._runs:
            return self._runs[key]
        fn = self.prog[fname]
        leaves = Leaves(self.prog, fn, self.N, tag)
        inp = leaves.inputs
        m = self.m[fname]
        ev = TermEval(inp, self.N)
        D = z3.And(list(inp.bounds) + [ev.pred(p, "pre") for p in m.domain])
        out = []
        for eqs in leaves.assignments(self.budget, self.rng):
            model = _model(eqs)
            if model is None or not z3.is_true(model.eval(D, model_completion=True)):
                continue
            path = run_concrete(lambda c: run_c(self.prog, inp, c), model, loop_cap=self.N + 4)
            if path.outcome.kind == "ret":
                out.append((model, inp, path.outcome))
        self._runs[key] = out
        return out

    def alpha(self, fname, inp, model):
        ev = TermEval(inp, self.N)
        return [_c(ev.ev(self.m[fname].alpha[n], "pre"), model) for n, _ in self.sigs[fname].params]

    def beta(self, fname, inp, out, model):
        ev = TermEval(inp, self.N, post_mem=out.post, ret=out.value)
        m = self.m[fname]
        return [_c(ev.ev(m.gamma_ret, None), model)] + [_c(ev.ev(t, None), model) for t in m.gamma_post.values()]

    # ------------------------------------------------------------ B
    def check_b(self, fname):
        seen = {}
        for model, inp, out in self.domain_runs(fname):
            a, b = _key(self.alpha(fname, inp, model)), _key(self.beta(fname, inp, out, model))
            if a in seen and seen[a] != b:
                return {"alpha": a, "beta1": seen[a], "beta2": b}
            seen.setdefault(a, b)
        return None

    # ------------------------------------------------------------ C
    def check_c(self, edge):
        if edge.producer not in self.m or edge.consumer not in self.m:
            return None
        from types import SimpleNamespace
        cx = SimpleNamespace(contracts=self.m)
        rp = _target_param(cx, edge)
        if rp is None:
            return None
        k = [n for n, _ in self.sigs[edge.consumer].params].index(rp)
        g_runs = self.domain_runs(edge.consumer, "g.")[:3] or [None]
        seen = {}
        for model, inp, out in self.domain_runs(edge.producer):
            bf = _key(self.beta(edge.producer, inp, out, model)[0])
            v = out.value
            for g in g_runs:
                ginp = make_c_inputs(self.prog[edge.consumer], self.N, "g.")
                gm = g[0] if g else None
                args = dict(g[1].args if g else ginp.args)
                args[edge.param] = v
                gi = CInputs(ginp.fn, args, (g[1] if g else ginp).mem, ginp.regions, ginp.bounds, "g.")
                merged = _model(_eqs_of(gm) if gm else [], _eqs_of(model))
                if merged is None:
                    continue
                ag = _key(_c(TermEval(gi, self.N).ev(self.m[edge.consumer].alpha[rp], "pre"), merged))
                kk = (bf, id(g))
                if kk in seen and seen[kk] != ag:
                    return {"beta_f": bf, "alpha_g1": seen[kk], "alpha_g2": ag}
                seen.setdefault(kk, ag)
        return None

    # ------------------------------------------------------------ D
    def observations(self, ep, inp, out, model):
        vals = []
        for o in self.p.observations.get(ep, ["ret"]):
            if o == "ret":
                vals.append(_c(out.value, model))
            else:
                p = inp.args[o]
                vals.append(_c(IntV(z3.Select(out.post[o], p.off), p.elem.bits, p.elem.signed), model))
        return vals

    def check_d_entry(self, ep):
        seen = {}
        for model, inp, out in self.domain_runs(ep):
            b, o = _key(self.beta(ep, inp, out, model)), _key(self.observations(ep, inp, out, model))
            if b in seen and seen[b] != o:
                return {"beta": b, "obs1": seen[b], "obs2": o}
            seen.setdefault(b, o)
        return None

    def check_d_cut(self, ep, callee, k, samples: int = 25):
        if callee not in self.m or any(isinstance(t, CPtr) for _, t in self.prog[callee].params):
            return None
        xs = self.domain_runs(ep)[:samples]
        ys = self.domain_runs(callee, "alt.")[:samples]
        for xm, xinp, _ in xs:
            seen = {}
            for ym, yinp, yout in ys:
                model = _model(_eqs_of(xm), _eqs_of(ym))
                if model is None:
                    continue
                alt = [yinp.args[n] for n, _ in self.prog[callee].params]

                def run(c):
                    it = _CutInterp(self.prog, c, xinp.mem, xinp.regions, cut=(callee, k), replacement=alt)
                    v = it.call(ep, [xinp.args[n] for n, _ in self.prog[ep].params])
                    o = Outcome("ret", v, post=it.mem)
                    return o
                try:
                    path = run_concrete(run, model, loop_cap=self.N + 4)
                except Exception:
                    continue
                if path.outcome.kind != "ret":
                    continue
                bf = _key(self.beta(callee, yinp, yout, model)[0])
                o = _key(self.observations(ep, xinp, path.outcome, model))
                if bf in seen and seen[bf] != o:
                    return {"beta_f": bf, "obs1": seen[bf], "obs2": o}
                seen.setdefault(bf, o)
        return None

    def verdict(self) -> dict:
        """{'B': {fn: cex}, 'C': {edge: cex}, 'D': {subject: cex}} (only violations)."""
        out = {"B": {}, "C": {}, "D": {}}
        for f in self.m:
            r = self.check_b(f)
            if r:
                out["B"][f] = r
        for e in self.p.edges:
            r = self.check_c(e)
            if r:
                out["C"][e.key()] = r
        for ep in self.p.entry_points:
            if ep not in self.m:
                continue
            r = self.check_d_entry(ep)
            if r:
                out["D"][ep] = r
            from types import SimpleNamespace
            for callee, k in _call_sites(SimpleNamespace(project=self.p, prog=self.prog), ep):
                r = self.check_d_cut(ep, callee, k)
                if r:
                    out["D"][f"{callee}@{ep}"] = r
        return out


def _eqs_of(model):
    return [d() == model[d] for d in model.decls() if d.arity() == 0]

"""Product checker for migration adapters (bounded).

Given C function F_C, Rust function F_R and adapter M = (D, alpha, gamma), search for a
C input x with D(x) such that one of the following holds:

  alpha-invalid  alpha(x) reads memory outside a valid region;
  obligation     a transition obligation (e.g. a frame condition) fails on F_C(x),
                 or gamma itself reads invalid memory;
  rust-panic     F_C(x) is defined but F_R(alpha(x)) panics;
  mismatch       F_R(alpha(x)) != gamma(x, F_C(x)).

C paths with undefined behaviour are excluded (obligations range over defined
executions only) and reported as warnings about the domain. All checks are bounded:
every C region has at most N elements and loops are unrolled up to `loop_cap`.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import z3

from . import dsl
from .cfront import CFunction, CInputs, CProgram, describe_c_input, make_c_inputs, run_c
from .engine import Path, explore, run_concrete
from .rustfront import RProgram, run_rust
from .semantics import TermEval
from .types import CFunPtr, CInt, CPtr, CVoid
from .values import concretize, val_eq


@dataclass
class Counterexample:
    kind: str
    model: object
    msg: str
    details: dict = field(default_factory=dict)

    def __str__(self):
        lines = [f"[{self.kind}] {self.msg}"]
        for k, v in self.details.items():
            lines.append(f"    {k}: {v}")
        return "\n".join(lines)


@dataclass
class CheckResult:
    ok: bool
    cex: Counterexample | None = None
    warnings: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)


class Problem:
    """An aligned C/Rust function pair plus the bounded-model configuration."""

    def __init__(self, cprog: CProgram, cname: str, rprog: RProgram, rname: str | None = None,
                 N: int = 3, loop_cap: int | None = None, merge: bool = True):
        self.cprog, self.rprog = cprog, rprog
        self.cfn: CFunction = cprog[cname]
        self.rfn = rprog[rname or cname]
        self.N = N
        self.loop_cap = loop_cap if loop_cap is not None else N + 2
        self.merge = merge  # state merging in the symbolic checks (docs/scaling_plan.md)
        self.inputs: CInputs = make_c_inputs(self.cfn, N)
        self._c_cache: dict = {}
        self._r_cache: dict = {}
        self._c_concrete: dict = {}

    @property
    def csig(self) -> dsl.CSig:
        return self.cfn.sig

    @property
    def rsig(self) -> dsl.RSig:
        return self.rfn.sig

    # ------------------------------------------------------------ pieces
    def domain(self, preds) -> object:
        ev = TermEval(self.inputs, self.N)
        return z3.And(list(self.inputs.bounds) + [ev.pred(p, "pre") for p in preds])

    def c_paths(self, D, merge: bool | None = None) -> list[Path]:
        merge = self.merge if merge is None else merge
        key = (D.sexpr(), merge)
        if key not in self._c_cache:
            self._c_cache[key] = explore(lambda ctx: run_c(self.cprog, self.inputs, ctx), [D],
                                         loop_cap=self.loop_cap, merge=merge)
        return self._c_cache[key]

    def alpha_values(self, adapter: dsl.Adapter):
        ev = TermEval(self.inputs, self.N)
        vals = [ev.ev(adapter.alpha[name], "pre") for name, _ in self.rsig.params]
        return vals, ev

    def rust_paths(self, adapter: dsl.Adapter, D) -> list[Path]:
        key = (tuple(adapter.alpha.items()), D.sexpr())
        if key not in self._r_cache:
            vals, _ = self.alpha_values(adapter)
            self._r_cache[key] = explore(
                lambda ctx: run_rust(self.rprog, self.rfn.name, vals, ctx, self.N), [D],
                loop_cap=self.loop_cap, merge=self.merge)
        return self._r_cache[key]

    def gamma(self, adapter: dsl.Adapter, c_out):
        ev = TermEval(self.inputs, self.N, post_mem=c_out.post, ret=c_out.value)
        ret = ev.ev(adapter.gamma_ret, None)
        post = {k: ev.ev(t, None) for k, t in adapter.gamma_post.items()}
        obl = z3.And([ev.pred(o, None) for o in adapter.obligations]) if adapter.obligations else z3.BoolVal(True)
        return ret, post, obl, ev

    def observation_eq(self, adapter, r_out, g_ret, g_post):
        cs = [val_eq(r_out.value, g_ret, self.N)]
        for k, gv in g_post.items():
            cs.append(val_eq(r_out.post[k], gv, self.N))
        return z3.And(cs)

    # ------------------------------------------------------------- check
    def check(self, adapter: dsl.Adapter) -> CheckResult:
        """Bounded check of an implementation against the contract `adapter`."""
        D = self.domain(adapter.domain)
        s = z3.Solver()
        s.add(D)
        if s.check() != z3.sat:
            return CheckResult(False, Counterexample("empty-domain", None, "D is unsatisfiable"))
        warnings = []

        # 1. alpha must only read valid memory
        _, aev = self.alpha_values(adapter)
        for cond, msg in aev.side:
            m = self._sat(s, z3.Not(cond))
            if m is not None:
                return CheckResult(False, self.cex("alpha-invalid", m, msg, adapter), warnings)

        cpaths = self.c_paths(D)
        defined = [p for p in cpaths if p.outcome.kind == "ret"]
        for p in cpaths:
            if p.outcome.kind == "ub":
                m = self._sat(s, p.cond)
                warnings.append(f"D admits undefined behaviour ({p.outcome.msg}); excluded. e.g. "
                                f"{self.describe_inputs(m) if m is not None else ''}")
            elif p.outcome.kind == "bound":
                warnings.append("a C path exceeded the loop bound; excluded from the bounded check")

        # 2. obligations and gamma well-definedness, per C path
        gammas = []
        for p in defined:
            g_ret, g_post, obl, gev = self.gamma(adapter, p.outcome)
            gammas.append((p, g_ret, g_post))
            m = self._sat(s, p.cond, z3.Not(obl))
            if m is not None:
                return CheckResult(False, self.cex("obligation", m, "transition obligation violated: " +
                                                   "; ".join(dsl.pretty(o) for o in adapter.obligations), adapter), warnings)
            for cond, msg in gev.side:
                m = self._sat(s, p.cond, z3.Not(cond))
                if m is not None:
                    return CheckResult(False, self.cex("obligation", m, "gamma reads invalid memory: " + msg, adapter), warnings)

        # 3. product of C paths and Rust paths
        rpaths = self.rust_paths(adapter, D)
        if any(r.outcome.kind == "bound" for r in rpaths):
            warnings.append("a Rust path exceeded the loop bound; excluded from the bounded check")
        for p, g_ret, g_post in gammas:
            for r in rpaths:
                if r.outcome.kind == "panic":
                    m = self._sat(s, p.cond, r.cond)
                    if m is not None:
                        return CheckResult(False, self.cex("rust-panic", m, f"Rust panics ({r.outcome.msg}) on a defined C input", adapter), warnings)
                elif r.outcome.kind == "ret":
                    m = self._sat(s, p.cond, r.cond, z3.Not(self.observation_eq(adapter, r.outcome, g_ret, g_post)))
                    if m is not None:
                        return CheckResult(False, self.cex("mismatch", m, "Rust observation differs from gamma(C transition)", adapter), warnings)
        return CheckResult(True, None, warnings, {"c_paths": len(cpaths), "rust_paths": len(rpaths)})

    def _sat(self, s: z3.Solver, *extra):
        s.push()
        s.add(*extra)
        r = s.check()
        m = s.model() if r == z3.sat else None
        s.pop()
        if r == z3.unknown:
            raise RuntimeError("solver returned unknown")
        return m

    # -------------------------------------------------- concrete replay
    def run_c_on(self, model):
        key = id(model)
        if key not in self._c_concrete:
            self._c_concrete[key] = (model, run_concrete(lambda ctx: run_c(self.cprog, self.inputs, ctx), model,
                                                         loop_cap=self.loop_cap * 4))
        return self._c_concrete[key][1]

    def run_rust_on(self, adapter, model):
        vals, _ = self.alpha_values(adapter)
        return run_concrete(lambda ctx: run_rust(self.rprog, self.rfn.name, vals, ctx, self.N), model,
                            loop_cap=self.loop_cap * 4)

    def consistent_on(self, adapter: dsl.Adapter, model) -> bool:
        """Cheap CEGIS filter: does `adapter` survive the concrete counterexample `model`?"""
        ev = lambda f: z3.is_true(model.eval(f, model_completion=True))
        if not ev(self.domain(adapter.domain)):
            return True
        _, aev = self.alpha_values(adapter)
        if not ev(aev.side_condition()):
            return False
        cp = self.run_c_on(model)
        if cp.outcome.kind != "ret":
            return True
        g_ret, g_post, obl, gev = self.gamma(adapter, cp.outcome)
        if not ev(obl) or not ev(gev.side_condition()):
            return False
        rp = self.run_rust_on(adapter, model)
        if rp.outcome.kind == "panic":
            return False
        if rp.outcome.kind != "ret":
            return True
        return ev(self.observation_eq(adapter, rp.outcome, g_ret, g_post))

    # ---------------------------------------------------------- reports
    def describe_inputs(self, model) -> dict:
        """Concrete C inputs (pre-state) under a model."""
        return {name: describe_c_input(self.inputs, name, model) for name, _ in self.cfn.params}

    def describe_transition(self, adapter, model) -> dict:
        d = {"C inputs": self.describe_inputs(model)}
        cp = self.run_c_on(model)
        if cp.outcome.kind == "ret":
            d["C return"] = concretize(cp.outcome.value, model)
            posts = {}
            for name, t in self.cfn.params:
                if isinstance(t, CPtr) and isinstance(t.elem, CInt) and not z3.is_true(
                        model.eval(self.inputs.args[name].null, model_completion=True)):
                    size = model.eval(self.inputs.regions[name].size, model_completion=True).as_long()
                    posts[name] = [concretize_int(z3.Select(cp.outcome.post[name], i), model, t.elem) for i in range(size)]
            d["C post-state"] = posts
            try:
                g_ret, g_post, _, _ = self.gamma(adapter, cp.outcome)
                d["expected Rust (gamma)"] = {"ret": concretize(g_ret, model),
                                              **{k: concretize(v, model) for k, v in g_post.items()}}
            except Exception as e:  # gamma may be undefined on this transition
                d["expected Rust (gamma)"] = f"<undefined: {e}>"
        else:
            d["C outcome"] = f"{cp.outcome.kind}: {cp.outcome.msg}"
        try:
            vals, _ = self.alpha_values(adapter)
            d["Rust inputs (alpha)"] = {n: concretize(v, model) for (n, _), v in zip(self.rsig.params, vals)}
            rp = self.run_rust_on(adapter, model)
            if rp.outcome.kind == "ret":
                d["actual Rust"] = {"ret": concretize(rp.outcome.value, model),
                                    **{k: concretize(v, model) for k, v in rp.outcome.post.items()}}
            else:
                d["actual Rust"] = f"{rp.outcome.kind}: {rp.outcome.msg}"
        except Exception as e:
            d["actual Rust"] = f"<error: {e}>"
        return d

    def cex(self, kind, model, msg, adapter) -> Counterexample:
        return Counterexample(kind, model, msg, self.describe_transition(adapter, model))


def concretize_int(term, model, t: CInt) -> int:
    n = model.eval(term, model_completion=True).as_long()
    if t.signed and n >= 1 << (t.bits - 1):
        n -= 1 << t.bits
    return n

"""C→Rust-specific test inputs: defined C wrap-around.

C defines unsigned arithmetic modulo 2^n and the conversion of negative values to
unsigned types; Rust (debug builds, `overflow-checks=on`) panics on the corresponding
`+`/`-`/`*`, and `as` silently reinterprets. Neither source mutants nor adapter
counterfactuals aim at these points, so a translation using plain `+` survives them.
This generator asks the solver, for every such operation on a defined source path, for an
input that makes it wrap, and returns those inputs as source tests (to be migrated
mechanically through the contract like any other test).
"""
from __future__ import annotations

from dataclasses import dataclass

import z3

from .cfront import CInterp, UBSignal, arith_conv, promote
from .checker import Problem
from .engine import Outcome, explore
from .types import CInt
from .values import IntV, convert_int


@dataclass
class WrapTest:
    model: object
    desc: str
    inputs: dict


class _WrapInterp(CInterp):
    """Records, at each unsigned wrap-around opportunity, the condition under which it wraps."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.wraps = []   # (description, wrap condition, path condition at that point)

    def _here(self):
        return list(self.ctx.pc) + list(self.ctx.guards)

    def binop(self, op, a, b):
        if op in ("+", "-", "*") and isinstance(a, IntV) and isinstance(b, IntV):
            t = arith_conv(CInt(a.bits, a.signed), CInt(b.bits, b.signed))
            if not t.signed:
                x, y = convert_int(a, t.bits, False).term, convert_int(b, t.bits, False).term
                cond = {"+": z3.Not(z3.BVAddNoOverflow(x, y, False)), "-": z3.ULT(x, y),
                        "*": z3.Not(z3.BVMulNoOverflow(x, y, False))}[op]
                self.wraps.append((f"unsigned `{op}` wraps around ({t})", cond, self._here()))
        return super().binop(op, a, b)

    def coerce(self, v, t):
        if isinstance(t, CInt) and not t.signed and isinstance(v, IntV) and v.signed:
            self.wraps.append((f"negative value converted to unsigned ({t})", v.term < 0, self._here()))
        return super().coerce(v, t)


def wrap_tests(problem: Problem, adapter=None, merge: bool = True) -> list[WrapTest]:
    D = problem.domain(adapter.domain if adapter is not None else problem.cfn.requires)

    def run(ctx):
        it = _WrapInterp(problem.cprog, ctx, problem.inputs.mem, problem.inputs.regions)
        try:
            v = it.call(problem.cfn.name, [problem.inputs.args[n] for n, _ in problem.cfn.params])
            out = Outcome("ret", v, post=it.mem)
        except UBSignal as e:
            out = Outcome("ub", post=it.mem, msg=str(e))
        out.wraps = it.wraps
        return out

    tests, seen = [], set()
    for p in explore(run, [D], loop_cap=problem.loop_cap, merge=merge):
        if p.outcome.kind != "ret":
            continue
        for desc, cond, here in p.outcome.wraps:
            if desc in seen:
                continue
            s = z3.Solver()
            s.add(D, p.cond, cond, *here)
            if s.check() == z3.sat:
                m = s.model()
                if problem.run_c_on(m).outcome.kind == "ret":
                    seen.add(desc)
                    tests.append(WrapTest(m, desc, problem.describe_inputs(m)))
    return tests

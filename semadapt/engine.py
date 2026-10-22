"""Path exploration by deterministic replay.

An interpreter calls `ctx.branch(cond)` at every data-dependent decision. In symbolic
mode the explorer forks (depth-first, by re-running the function with a longer
decision prefix); in concrete mode a z3 model decides every branch, so the same
interpreter code doubles as a concrete executor for counterexamples and tests.

State merging (docs/scaling_plan.md, phase 1): with `merge=True` interpreters may run
both sides of a branch under a *guard* and merge the results. Decisions taken under
guards G are recorded as `G => c`; a path-terminating event under G commits G to the
path condition (`commit_guards`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import z3

from . import deadline


class BoundExceeded(Exception):
    """A loop ran past the unrolling bound; the path is outside the bounded model."""


class Infeasible(Exception):
    pass


@dataclass
class Outcome:
    kind: str                 # 'ret' | 'ub' | 'panic' | 'bound'
    value: Any = None         # return value (abstract value)
    post: Any = None          # interpreter-specific post-state
    msg: str = ""


@dataclass
class Path:
    pc: list
    outcome: Outcome

    @property
    def cond(self):
        return z3.And(self.pc) if self.pc else z3.BoolVal(True)


class PathCtx:
    def __init__(self, solver: z3.Solver | None, prefix: list, model=None, loop_cap: int = 8,
                 merge: bool = False):
        self.solver = solver
        self.prefix = prefix
        self.model = model
        self.loop_cap = loop_cap
        self.merge = merge and model is None
        self.pc: list = []
        self.guards: list = []
        self.decisions: list = []
        self.alternatives: list = []

    # ------------------------------------------------------------ guards
    def push_guard(self, g):
        self.guards.append(g)

    def pop_guard(self):
        if self.guards:  # may already be committed by a path-terminating event
            self.guards.pop()

    def commit_guards(self):
        """The current guarded region is really taken (a path-terminating event happened)."""
        if self.guards:
            self.pc.append(z3.And(self.guards))
            self.guards = []

    # ------------------------------------------------- speculation points
    def spec_begin(self):
        """Start merging a branch. Returns (mode, k): mode 'M' = speculate both sides;
        True/False = replay of a forced fork (after a speculated side terminated the path).
        Speculation sites are decision points too, so replay stays deterministic."""
        k = len(self.decisions)
        mode = self.prefix[k] if k < len(self.prefix) else "M"
        self.decisions.append(mode)
        return mode, k

    def spec_abort(self, k: int, failed_side: bool):
        """A path-terminating event happened inside the speculated `failed_side` (True =
        then-side) at speculation point k: the other side must still be explored, by a
        replay that forks normally at k and takes it."""
        if self.model is None:
            self.alternatives.append(self.decisions[:k] + [not failed_side])

    def forced(self, cond, side: bool):
        """Record the forced-fork direction of a replayed speculation point."""
        taken = cond if side else z3.Not(cond)
        self.pc.append(z3.Implies(z3.And(self.guards), taken) if self.guards else taken)

    def feasible(self, cond) -> bool:
        """Is `cond` possible on this path (under the current guards)?"""
        cond = z3.simplify(cond)
        if z3.is_true(cond) or z3.is_false(cond):
            return z3.is_true(cond)
        if self.model is not None:
            return z3.is_true(self.model.eval(cond, model_completion=True))
        return self._sat(cond)

    def _sat(self, extra) -> bool:
        deadline.check()
        self.solver.set("timeout", deadline.ms_left())
        self.solver.push()
        self.solver.add(*self.pc, *self.guards, extra)
        r = self.solver.check()
        self.solver.pop()
        if r == z3.unknown:
            raise deadline.Timeout()
        return r == z3.sat

    def branch(self, cond) -> bool:
        deadline.check()
        cond = z3.simplify(cond)
        if z3.is_true(cond):
            return True
        if z3.is_false(cond):
            return False
        if self.model is not None:
            d = z3.is_true(self.model.eval(cond, model_completion=True))
        else:
            k = len(self.decisions)
            if k < len(self.prefix):
                d = self.prefix[k]
            else:
                t_ok, f_ok = self._sat(cond), self._sat(z3.Not(cond))
                if t_ok and f_ok:
                    d = True
                    self.alternatives.append(self.decisions + [False])
                elif t_ok:
                    d = True
                elif f_ok:
                    d = False
                else:
                    raise Infeasible()
            self.decisions.append(d)
        taken = cond if d else z3.Not(cond)
        self.pc.append(z3.Implies(z3.And(self.guards), taken) if self.guards else taken)
        return d

    def check_loop(self, count: int):
        if count > self.loop_cap:
            self.commit_guards()
            raise BoundExceeded()


def explore(run: Callable[[PathCtx], Outcome], base: list, loop_cap: int = 8,
            max_paths: int = 5000, merge: bool = False) -> list[Path]:
    """Enumerate all feasible paths of `run` under the constraints `base`."""
    deadline.check()
    solver = z3.Solver()
    solver.set("timeout", deadline.ms_left())
    solver.add(*base)
    r = solver.check()
    if r == z3.unknown:
        raise deadline.Timeout()
    if r != z3.sat:
        return []
    pending = [[]]
    paths = []
    while pending:
        prefix = pending.pop()
        ctx = PathCtx(solver, prefix, loop_cap=loop_cap, merge=merge)
        try:
            out = run(ctx)
        except BoundExceeded:
            out = Outcome("bound", msg="loop bound exceeded")
        except Infeasible:
            continue
        paths.append(Path(ctx.pc, out))
        pending.extend(ctx.alternatives)
        if len(paths) > max_paths:
            raise RuntimeError("path explosion")
    return paths


def run_concrete(run: Callable[[PathCtx], Outcome], model, loop_cap: int = 64) -> Path:
    ctx = PathCtx(None, [], model=model, loop_cap=loop_cap)
    try:
        out = run(ctx)
    except BoundExceeded:
        out = Outcome("bound", msg="loop bound exceeded")
    return Path(ctx.pc, out)

"""Source-only validation of candidate interface mappings (README-2, checks A–D).

No target code is needed: every check is a query over one or two symbolic copies of the
*source* program. A contract for f is `M_f = (D_f, alpha_f, beta_f)` with
`f_t(alpha_f(x)) = beta_f(x, f_s(x))` (beta may read Return, Pre(.), Post(.)).

  A  contracts parse and type-check against their target signatures; at every data-flow
     edge f -> g.p either the representations agree (identity adapter) or an adapter is
     required (its existence is check C; with `direct_composition` it is a failure).
  B  realizability:  alpha(x1) = alpha(x2)  =>  beta(x1, f(x1)) = beta(x2, f(x2))
  C  adapter existence at f -> g.p:  beta_f(v1) = beta_f(v2)  =>  alpha_g(..v1..) = alpha_g(..v2..)
  D  observational adequacy at entry points E:
       (entry)    beta_E(x1, E(x1)) = beta_E(x2, E(x2))  =>  Obs_E(x1) = Obs_E(x2)
       (internal) for each call site of f inside E, running E once normally (value v1 = f(args))
                  and once with that call returning v2 = f(y) for another input y:
                  beta_f(args, v1) = beta_f(y, v2)  =>  Obs_E(run1) = Obs_E(run2)

A counterexample definitively rejects a mapping. Passing is bounded evidence
(`validated`), except when the exploration was exhaustive (`certified`): loop-free code,
no array-valued inputs, no path cut by the loop bound.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import z3
from pycparser import c_ast

from . import deadline, dsl
from .cfront import (CInputs, CInterp, CUnsupported, UBSignal, describe_c_input, field_region, field_type,
                     leaf_paths, make_c_inputs)
from .engine import Outcome, explore
from .project import Edge, Project
from .semantics import TermEval
from .state import CounterexampleState, MigrationState
from .syntax import SyntaxError_, parse_struct_decls
from .types import CInt, CPtr, RRef, RUnit
from .values import IntV, PtrV, SeqV, StructV, UnitV, concretize, u64, val_eq


@dataclass
class Finding:
    check: str
    subject: str
    ok: bool
    obligation: str
    detail: str = ""
    counterexample: dict | None = None
    affected: list = field(default_factory=list)
    exhaustive: bool = False
    timed_out: bool = False
    unsupported: bool = False

    @property
    def verdict(self) -> str:
        """counterexample | valid | timeout | unsupported (the C code leaves the supported subset)"""
        if not self.ok:
            return "counterexample"
        if self.unsupported:
            return "unsupported"
        return "timeout" if self.timed_out else "valid"

    def __str__(self):
        tag = {"counterexample": "FAIL", "timeout": "TIMEOUT", "valid": "PASS",
               "unsupported": "UNSUPPORTED"}[self.verdict]
        head = f"[{self.check}] {tag} {self.subject}: {self.obligation}"
        if self.detail:
            head += f"\n      {self.detail}"
        if self.counterexample:
            for k, v in self.counterexample.items():
                head += f"\n      {k}: {v}"
        return head


# ------------------------------------------------------------- utilities


class Side:
    """One symbolic copy of a source function's inputs."""

    def __init__(self, ctx: "Context", fname: str, tag: str, args: dict | None = None):
        self.ctx = ctx
        self.fn = ctx.prog[fname]
        base = make_c_inputs(self.fn, ctx.N, tag)
        if args:
            base = CInputs(base.fn, {**base.args, **args}, base.mem, base.regions, base.bounds, tag)
        self.inputs = base

    def ev(self, post=None, ret=None) -> TermEval:
        return TermEval(self.inputs, self.ctx.N, post_mem=post, ret=ret)

    def domain(self, m: dsl.Adapter):
        ev = self.ev()
        return z3.And(list(self.inputs.bounds) + [ev.pred(p, "pre") for p in m.domain])

    def paths(self, D, run=None):
        from .cfront import run_c
        run = run or (lambda c: run_c(self.ctx.prog, self.inputs, c))
        return explore(run, [D], loop_cap=self.ctx.loop_cap, merge=True)

    def alpha(self, m: dsl.Adapter, rsig: dsl.RSig) -> list:
        ev = self.ev()
        return [ev.ev(m.alpha[n], "pre") for n, _ in rsig.params]

    def beta(self, m: dsl.Adapter, out: Outcome) -> list:
        ev = self.ev(post=out.post, ret=out.value)
        return [ev.ev(m.gamma_ret, None)] + [ev.ev(t, None) for t in m.gamma_post.values()]

    def describe(self, model) -> dict:
        out = {}
        for name, _ in self.fn.params:
            try:
                out[name] = describe_c_input(self.inputs, name, model)
            except (TypeError, KeyError):
                out[name] = type(self.inputs.args[name]).__name__
        return out


def _eqs(xs, ys, N):
    return z3.And([val_eq(x, y, N) for x, y in zip(xs, ys)] or [z3.BoolVal(True)])


def _show(vals, model):
    out = []
    for v in vals:
        try:
            out.append(concretize(v, model))
        except TypeError:
            out.append(type(v).__name__)
    return out[0] if len(out) == 1 else out


def _loop_free(fn) -> bool:
    class V(c_ast.NodeVisitor):
        found = False

        def visit_For(self, n):
            self.found = True

        visit_While = visit_DoWhile = visit_For
    v = V()
    v.visit(fn.body)
    return not v.found


class Context:
    """Everything the checks need: source program, parsed contracts, target signatures."""

    def __init__(self, project: Project, state: MigrationState):
        self.project = project
        self.state = state
        self.prog = project.program
        self.N = project.N
        self.loop_cap = project.N + 2
        self.structs = parse_struct_decls(state.types)
        self.contracts: dict = {}
        self.sigs: dict = {}
        self.errors: dict = {}
        for name, fs in state.functions.items():
            if fs.contract is None:
                self.errors[name] = "no contract proposed"
                continue
            try:
                self.sigs[name] = fs.contract.signature(self.structs)
                self.contracts[name] = fs.contract.adapter(self.structs)
            except (SyntaxError_, KeyError, IndexError, ValueError) as e:
                self.errors[name] = f"contract does not parse: {e}"

    def exhaustive(self, *fnames) -> bool:
        for f in fnames:
            fn = self.prog[f]
            if not _loop_free(fn) or any(isinstance(t, CPtr) and isinstance(t.elem, CInt) and
                                         not _scalar_location(self.contracts.get(f), p)
                                         for p, t in fn.params):
                return False
        return True


def _scalar_location(m, p) -> bool:
    """Pointer parameter used only as a single location (ValidRegion(p, 1) in D)."""
    if m is None:
        return False
    return any(isinstance(d, dsl.ValidRegion) and d.p == dsl.Var(p) and d.n == dsl.lit(1)
               for d in _conjuncts(m.domain))


def _conjuncts(ps):
    for p in ps:
        if isinstance(p, dsl.And):
            yield from _conjuncts(p.ps)
        else:
            yield p


SOLVER_TIMEOUT_MS = 20000      # cap for one query
CHECK_TIMEOUT_S = 30.0         # wall-clock budget for one finding (exploration + queries)
_stats = {"unknown": 0}


def _solve(*fs):
    # Two-copy queries assert many equalities between the copies (alpha(x1) = alpha(x2)...);
    # substituting them first avoids bit-blasting products such as qty1*price1 vs qty2*price2.
    deadline.check()
    s = z3.Then("simplify", "propagate-values", "solve-eqs", "smt").solver()
    s.set("timeout", deadline.ms_left(SOLVER_TIMEOUT_MS))
    s.add(*fs)
    r = s.check()
    if r == z3.unknown:
        _stats["unknown"] += 1   # no counterexample found, but none ruled out either
        deadline.check()
    return s.model() if r == z3.sat else None


def _memo(cx, kind: str, subject: str, deps: list, compute, extra=()):
    """Incremental re-checking: a finding is reused while the contracts it depends on (and
    the global settings) are unchanged. Findings with solver timeouts are inconclusive:
    they never count as exhaustive."""
    from dataclasses import asdict
    fp = json.dumps([cx.state.types, cx.N, cx.project.direct_composition, cx.project.observations,
                     [asdict(cx.state.functions[d].contract) if cx.state.functions[d].contract else None
                      for d in deps], list(extra), CHECK_TIMEOUT_S, SOLVER_TIMEOUT_MS], sort_keys=True, default=str)
    cache = cx.project.__dict__.setdefault("_check_cache", {})
    key = (kind, subject, fp)
    if key in cache:
        return cache[key]
    f = _timed(kind, subject, deps, compute)
    cache[key] = f
    return f


def _timed(kind: str, subject: str, deps: list, compute) -> Finding:
    """Run one finding's computation under the check budget: counterexample, valid, timeout
    (or unsupported, when the C code leaves the supported subset)."""
    kind = kind[0]   # memo keys such as "A2" report as check "A"
    before = _stats["unknown"]
    t0 = time.monotonic()
    try:
        with deadline.budget(CHECK_TIMEOUT_S):
            f = compute()
    except deadline.Timeout:
        return Finding(kind, subject, True, "decided within the time budget",
                       f"timeout after {time.monotonic() - t0:.1f}s (budget {CHECK_TIMEOUT_S:g}s): "
                       "neither a counterexample nor validity was established",
                       affected=list(deps), timed_out=True)
    except CUnsupported as e:   # outside the supported C subset: undecided, and said so
        return Finding(kind, subject, True, "C code within the supported subset", f"unsupported: {e}",
                       affected=list(deps), unsupported=True)
    except (TypeError, KeyError, ValueError, AttributeError) as e:  # ill-shaped contract values
        return Finding(kind, subject, False, "contract can be evaluated", f"evaluation failed: {e}", affected=list(deps))
    if _stats["unknown"] > before and f.ok:
        f.timed_out = True
        f.exhaustive = False
        f.detail = (f.detail + " " if f.detail else "") + "(a solver query timed out: not decided)"
    return f


# ------------------------------------------------------------------ check A


def check_a(cx: Context) -> list[Finding]:
    out = []
    for name in cx.project.functions:
        if name in cx.errors:
            out.append(Finding("A", name, False, "contract is well-formed", cx.errors[name], affected=[name]))
            continue
        fixed = cx.project.fixed_interfaces.get(name)
        if fixed is not None:
            from .syntax import parse_signature, print_signature
            want = parse_signature(fixed, cx.structs)
            if print_signature(want) != print_signature(cx.sigs[name]):
                out.append(Finding("A", name, False, "target signature respects the prescribed interface",
                                   f"prescribed `{fixed}`, proposed `{print_signature(cx.sigs[name])}`",
                                   affected=[name]))
                continue
        try:
            dsl.typecheck_adapter(cx.contracts[name], cx.prog[name].sig, cx.sigs[name], cx.structs)
            out.append(Finding("A", name, True, "contract type-checks against its target signature",
                               exhaustive=True))
        except dsl.AdapterTypeError as e:
            out.append(Finding("A", name, False, "contract type-checks against its target signature",
                               str(e), affected=[name]))
            continue
        out.append(_memo(cx, "A2", name, [name], lambda name=name: _a_semantic(cx, name)))
    for e in cx.project.edges:
        out.append(_timed("A", e.key(), [e.producer, e.consumer], lambda e=e: _edge_requirement(cx, e)))
    for e in cx.project.arg_edges:
        f = _arg_mutability(cx, e)
        if f is not None:
            out.append(f)
    return out


def _rust_param_of(cx, fname: str, cparam: str):
    """(Rust parameter, its type) whose alpha reads C parameter `cparam` of `fname`, or None."""
    m = cx.contracts.get(fname)
    if m is None or fname not in cx.sigs:
        return None
    types = dict(cx.sigs[fname].params)
    for rp, t in m.alpha.items():
        if cparam in dsl.free_vars(t):
            return rp, types.get(rp)
    return None


def _is_mut_ref(t) -> bool:
    return isinstance(t, RRef) and t.mut


def _arg_mutability(cx: Context, e) -> Finding | None:
    """A caller passing its own pointer parameter to a callee whose Rust interface takes that
    memory as `&mut`, while the caller's interface holds it only as `&T` or by value: safe Rust
    cannot hand over the caller's data mutably, so the caller must pass a copy, and the
    callee's write never reaches the caller's data. Like an edge that needs an adapter, this is
    a failure only under `direct_composition`; otherwise check D (cut over the callee's memory
    effect) decides whether losing that write is observable. Structural: no solver."""
    caller, callee = _rust_param_of(cx, e.caller, e.cparam), _rust_param_of(cx, e.callee, e.param)
    if caller is None or callee is None:
        return None
    (crp, ct), (grp, gt) = caller, callee
    if not (_is_mut_ref(gt) and not _is_mut_ref(ct)):
        return Finding("A", e.key(), True, f"{e.caller} can pass `{e.cparam}` to {e.callee} directly",
                       exhaustive=True)
    ob = f"{e.caller} can pass `{e.cparam}` to {e.callee} directly"
    detail = (f"{e.caller} passes its parameter `{e.cparam}` to {e.callee}, whose interface takes it as "
              f"`{gt}`, but {e.caller}'s interface gives it only `{ct}`: the Rust {e.caller} must pass a copy, "
              f"so {e.callee}'s write does not reach {e.caller}'s data")
    cex = {"caller": f"{e.caller}({crp}: {ct})", "callee": f"{e.callee}({grp}: {gt})",
           "C call": f"{e.callee}({e.cparam}) in {e.caller}, line {e.line}"}
    if cx.project.direct_composition:
        return Finding("A", e.key(), False, ob, detail + "; direct composition is required", cex,
                       [e.caller, e.callee], exhaustive=True)
    return Finding("A", e.key(), True, ob, detail + " (requires a copy; check D decides whether that is observable)",
                   cex, exhaustive=True)


def _a_semantic(cx: Context, name: str) -> Finding:
    """Source-only well-formedness of one contract: alpha/beta read only memory that D makes
    valid, and every transition obligation (e.g. a frame condition) holds on every defined
    C execution."""
    from .syntax import print_term
    m = cx.contracts[name]
    # correspondence: the expected final value of a Rust `&mut` parameter must be described
    # from the post-state of the C memory it maps (information adequacy alone accepts e.g.
    # `beta.post.a = Pre(SliceMut(a, n))` whenever the C effect is computable from the inputs)
    for rp, t in m.gamma_post.items():
        mapped = {v for v in dsl.free_vars(m.alpha.get(rp)) if isinstance(cx.prog[name].sig.ptype(v), CPtr)}
        posted = set()
        for sub in dsl.subterms(t):
            if isinstance(sub, dsl.Post):
                posted |= dsl.free_vars(sub.e)
        if mapped and not mapped & posted:
            return Finding("A", name, False, f"beta.post.{rp} describes the post-state of {sorted(mapped)}",
                           f"`{dsl.pretty(t)}` does not read Post(...) of the C memory behind alpha.{rp}",
                           affected=[name])
    s = Side(cx, name, "")
    D = s.domain(m)
    ev = s.ev()
    for n, _ in cx.sigs[name].params:
        ev.ev(m.alpha[n], "pre")
    for cond, msg in ev.side:
        mdl = _solve(D, z3.Not(cond))
        if mdl is not None:
            return Finding("A", name, False, "alpha reads only memory that D makes valid", msg,
                           {"x": s.describe(mdl)}, [name])
    paths = s.paths(D)
    for p in paths:
        if p.outcome.kind == "ub":
            # the C behaviour is undefined on an input the contract admits: no oracle exists
            mdl = _solve(D, p.cond)
            if mdl is not None:
                return Finding("A", name, False, "D excludes undefined behaviour of the C function",
                               f"C execution is undefined ({p.outcome.msg}); strengthen `requires`",
                               {"x": s.describe(mdl)}, [name])
    for p in paths:
        if p.outcome.kind != "ret":
            continue
        gev = s.ev(post=p.outcome.post, ret=p.outcome.value)
        gev.ev(m.gamma_ret, None)
        for t in m.gamma_post.values():
            gev.ev(t, None)
        obls = [(o, gev.pred(o, None)) for o in m.obligations]
        for cond, msg in gev.side:
            mdl = _solve(D, p.cond, z3.Not(cond))
            if mdl is not None:
                return Finding("A", name, False, "beta reads only memory that D makes valid", msg,
                               {"x": s.describe(mdl)}, [name])
        for o, f in obls:
            mdl = _solve(D, p.cond, z3.Not(f))
            if mdl is not None:
                return Finding("A", name, False, f"obligation holds on every C transition: {print_term(o)}",
                               "the C function violates the contract's transition obligation",
                               {"x": s.describe(mdl)}, [name])
    bound = any(p.outcome.kind == "bound" for p in paths)
    return Finding("A", name, True, "alpha/beta read only valid memory; obligations hold",
                   exhaustive=not bound and cx.exhaustive(name))


def _edge_requirement(cx: Context, e: Edge) -> Finding:
    """Does the producer's target value already have the consumer's representation?"""
    if not _edge_ready(cx, e):
        return Finding("A", e.key(), False, "edge can be checked", "producer or consumer contract missing",
                       affected=[e.producer, e.consumer])
    ret_t = cx.sigs[e.producer].ret
    want_t = dict(cx.sigs[e.consumer].params).get(_target_param(cx, e))
    if want_t is None:
        return Finding("A", e.key(), True, "data-flow edge",
                       f"{e.consumer}.{e.param} is not a target input (consumed by the mapping)",
                       exhaustive=True)
    from .types import compatible, strip_ref
    same_type = compatible(strip_ref(ret_t), strip_ref(want_t))
    model = None
    if same_type:
        model = _edge_query(cx, e, identity=True)
    st = cx.state.edges.get(e.key())
    direct = same_type and model is None
    if st is not None:
        st.requirement = "direct" if direct else "adapter"
    if direct:
        return Finding("A", e.key(), True, "producer output is directly the consumer input (identity adapter)",
                       exhaustive=cx.exhaustive(e.producer, e.consumer))
    why = (f"types differ: {e.producer} returns {ret_t}, {e.consumer} expects {want_t}" if not same_type
           else "same type but the values differ (an adapter is needed)")
    if cx.project.direct_composition:
        return Finding("A", e.key(), False, "direct composition is required", why,
                       counterexample=model, affected=[e.producer, e.consumer])
    return Finding("A", e.key(), True, "adapter required (existence: check C)", why)


def _target_param(cx, e: Edge) -> str | None:
    """The Rust parameter whose alpha reads the consumer's C parameter `e.param`."""
    m = cx.contracts[e.consumer]
    for rp, t in m.alpha.items():
        if e.param in dsl.free_vars(t):
            return rp
    return None


def _edge_ready(cx, e: Edge) -> bool:
    return e.producer in cx.contracts and e.consumer in cx.contracts


def _edge_query(cx: Context, e: Edge, identity: bool):
    """identity=True: find v with beta_f(v) != alpha_g(v)  (identity adapter fails)
       identity=False: find v1, v2 with beta_f(v1) == beta_f(v2), alpha_g(v1) != alpha_g(v2)."""
    mf, mg = cx.contracts[e.producer], cx.contracts[e.consumer]
    rp = _target_param(cx, e)
    copies = [Side(cx, e.producer, "f1.")] + ([] if identity else [Side(cx, e.producer, "f2.")])
    Ds = [c.domain(mf) for c in copies]
    path_sets = [[p for p in c.paths(D) if p.outcome.kind == "ret"] for c, D in zip(copies, Ds)]
    g_sides = []
    shared = Side(cx, e.consumer, "g.")
    for c, paths in zip(copies, path_sets):
        g_sides.append([])
        for p in paths:
            gs = Side(cx, e.consumer, "g.", args={e.param: p.outcome.value})
            gs.inputs = CInputs(gs.inputs.fn, gs.inputs.args, shared.inputs.mem, shared.inputs.regions,
                                shared.inputs.bounds, "g.")
            g_sides[-1].append(gs)
    names = [n for n, _ in cx.sigs[e.consumer].params]
    k = names.index(rp)
    if identity:
        (c,), (paths,), (D,) = copies, path_sets, Ds
        for p, gs in zip(paths, g_sides[0]):
            bf = c.beta(mf, p.outcome)[0]
            ag = gs.alpha(mg, cx.sigs[e.consumer])[k]
            m = _solve(D, gs.domain(mg), p.cond, z3.Not(val_eq(bf, ag, cx.N)))
            if m is not None:
                return {"source value at the edge": _show([p.outcome.value], m),
                        f"beta_{e.producer}(v)": _show([bf], m), f"alpha_{e.consumer}(v)": _show([ag], m)}
        return None
    for p1, g1 in zip(path_sets[0], g_sides[0]):
        b1 = copies[0].beta(mf, p1.outcome)[0]
        a1 = g1.alpha(mg, cx.sigs[e.consumer])[k]
        for p2, g2 in zip(path_sets[1], g_sides[1]):
            b2 = copies[1].beta(mf, p2.outcome)[0]
            a2 = g2.alpha(mg, cx.sigs[e.consumer])[k]
            m = _solve(Ds[0], Ds[1], g1.domain(mg), g2.domain(mg), p1.cond, p2.cond,
                       val_eq(b1, b2, cx.N), z3.Not(val_eq(a1, a2, cx.N)))
            if m is not None:
                return {"v1": _show([p1.outcome.value], m), "v2": _show([p2.outcome.value], m),
                        f"beta_{e.producer}(v1) = beta_{e.producer}(v2)": _show([b1], m),
                        f"alpha_{e.consumer}(v1)": _show([a1], m), f"alpha_{e.consumer}(v2)": _show([a2], m)}
    return None


# ------------------------------------------------------------------ check B


def check_b(cx: Context) -> list[Finding]:
    return [_memo(cx, "B", name, [name], lambda name=name, m=m: _b_one(cx, name, m))
            for name, m in cx.contracts.items()]


def _b_one(cx: Context, name: str, m) -> Finding:
    if True:
        sig = cx.sigs[name]
        s1 = Side(cx, name, "")
        s2 = Side(cx, name, "x2.", args=_shared_callbacks(cx, s1, name))
        D1, D2 = s1.domain(m), s2.domain(m)
        a1, a2 = s1.alpha(m, sig), s2.alpha(m, sig)
        same_in = _eqs([v for v in a1 if not _opaque(v)], [v for v in a2 if not _opaque(v)], cx.N)
        p1s = [p for p in s1.paths(D1) if p.outcome.kind == "ret"]
        p2s = [p for p in s2.paths(D2) if p.outcome.kind == "ret"]
        bound = any(p.outcome.kind == "bound" for p in s1.paths(D1))
        found = None
        for p1 in p1s:
            b1 = s1.beta(m, p1.outcome)
            for p2 in p2s:
                b2 = s2.beta(m, p2.outcome)
                mdl = _solve(D1, D2, same_in, p1.cond, p2.cond, z3.Not(_eqs(b1, b2, cx.N)))
                if mdl is not None:
                    found = {"x1": s1.describe(mdl), "x2": s2.describe(mdl),
                             "alpha(x1) = alpha(x2)": _show(a1, mdl),
                             "beta(x1, f(x1))": _show(b1, mdl), "beta(x2, f(x2))": _show(b2, mdl)}
                    break
            if found:
                break
        ob = "alpha(x1) = alpha(x2) => beta(x1, f(x1)) = beta(x2, f(x2))"
        if found:
            return Finding("B", name, False, ob, "the target function cannot exist: two source inputs "
                           "collapse to the same target input but require different target outputs",
                           found, [name])
        return Finding("B", name, True, ob, exhaustive=not bound and cx.exhaustive(name))


def _opaque(v) -> bool:
    from .values import ClosureV
    return isinstance(v, ClosureV)


# ------------------------------------------------------------------ check C


def check_c(cx: Context) -> list[Finding]:
    out = []
    for e in cx.project.edges:
        if not _edge_ready(cx, e) or _target_param(cx, e) is None:
            continue
        st = cx.state.edges.get(e.key())
        if st is not None and st.requirement == "direct":
            out.append(Finding("C", e.key(), True, "identity adapter suffices",
                               exhaustive=cx.exhaustive(e.producer, e.consumer)))
            continue
        ob = f"beta_{e.producer}(v1) = beta_{e.producer}(v2) => alpha_{e.consumer}(v1) = alpha_{e.consumer}(v2)"
        f = _memo(cx, "C", e.key(), [e.producer, e.consumer],
                  lambda e=e, ob=ob: _c_one(cx, e, ob), extra=[st.requirement if st else None])
        out.append(f)
        if st is not None:
            if f.ok:
                st.status = "validated"
            else:
                st.requirement, st.status = "impossible", "falsified"
    return out


def _c_one(cx: Context, e: Edge, ob: str) -> Finding:
    if True:
        cex = _edge_query(cx, e, identity=False)
        if cex:
            return Finding("C", e.key(), False, ob, "no adapter can exist: the producer's target value "
                           "merges values the consumer's mapping distinguishes", cex, [e.producer, e.consumer])
        return Finding("C", e.key(), True, ob, exhaustive=cx.exhaustive(e.producer, e.consumer))


# ------------------------------------------------------------------ check D


class _CutInterp(CInterp):
    """Interpreter for an entry point that can replace one call site's result.

    effects=False: the call's return value is replaced by the callee's result on `replacement`.
    effects=True (callees with pointer parameters): the callee instead runs on the caller's
    pointers, but with fresh memory behind them and `replacement` scalars; every cell it writes
    keeps the value it wrote, every other cell keeps the caller's actual value. That is
    another transition the callee could make, so its memory effect is cut, not just its result."""

    def __init__(self, *a, cut=None, replacement=None, effects=False, **k):
        super().__init__(*a, **k)
        self.cut = cut              # (callee, occurrence index) or None
        self.replacement = replacement
        self.effects = effects
        self.seen = {}
        self.captured = None        # (args, result) at the cut; with effects: (args, result, pre, post)

    def call(self, name, args):
        if self.cut is not None and self.depth == 1 and name == self.cut[0]:
            i = self.seen.get(name, 0)
            self.seen[name] = i + 1
            if i == self.cut[1]:
                if self.effects:
                    return self._call_effects(name, args)
                if self.replacement is not None:
                    alt_args = self.replacement
                    v = super().call(name, alt_args)
                    self.captured = (alt_args, v)
                    return v
                v = super().call(name, args)
                self.captured = (args, v)
                return v
        return super().call(name, args)

    def _call_effects(self, name, args):
        if self.replacement is None:
            pre = dict(self.mem)
            v = super().call(name, args)
            self.captured = (args, v, pre, dict(self.mem))
            return v
        call_args = [a if isinstance(a, PtrV) else r for a, r in zip(args, self.replacement)]
        bases = {a.region for a in args if isinstance(a, PtrV) and a.region is not None}
        keys = [k for k in self.mem if any(k == b or k.startswith(b + ".") for b in bases)]
        actual = dict(self.mem)
        alt_pre = {k: z3.Array(f"cut!{k}!pre", self.mem[k].domain(), self.mem[k].range()) for k in keys}
        self.mem.update(alt_pre)
        # shadow arrays "was this cell written?": kept in self.mem so state merging merges them too
        for k in keys:
            self.mem[_WR + k] = z3.K(self.mem[k].domain(), z3.BoolVal(False))
        pre = dict(alt_pre)
        pre.update({k: v for k, v in actual.items() if k not in alt_pre})
        v = super().call(name, call_args)
        post = {k: x for k, x in self.mem.items() if not k.startswith(_WR)}
        i = z3.BitVec("cut!i", 64)
        for k in keys:   # splice: cells the alternative run wrote, the caller's values elsewhere
            wr = self.mem.pop(_WR + k)
            self.mem[k] = z3.Lambda([i], z3.If(wr[i], post[k][i], actual[k][i]))
        self.captured = (call_args, v, pre, post)
        return v

    def _mark(self, key, off):
        wk = _WR + key
        if wk in self.mem:
            self.mem[wk] = z3.Store(self.mem[wk], off, z3.BoolVal(True))

    def store(self, p, v):
        r = super().store(p, v)
        if isinstance(p.elem, CInt):
            self._mark(p.region, p.off)
        return r

    def store_path(self, p, path, v):
        r = super().store_path(p, path, v)
        for leaf, _ in leaf_paths(field_type(p.elem, path)):
            self._mark(field_region(p.region, path + leaf), p.off)
        return r


_WR = "\x00written:"


def _run_entry(cx, side: Side, cut=None, replacement=None, effects=False):
    def run(ctx):
        it = _CutInterp(cx.prog, ctx, side.inputs.mem, side.inputs.regions, cut=cut, replacement=replacement,
                        effects=effects)
        try:
            v = it.call(side.fn.name, [side.inputs.args[n] for n, _ in side.fn.params])
            out = Outcome("ret", v, post=it.mem)
        except UBSignal as e:
            out = Outcome("ub", post=it.mem, msg=str(e))
        out.captured = it.captured
        out.regions = it.regions
        return out
    return run


def _observations(cx, side: Side, out: Outcome, obs: list) -> list:
    """Observed values, for reporting: the return value, and the valid contents of each
    observed pointer parameter after the call."""
    vals = []
    for o in obs:
        if o == "ret":
            vals.append(out.value)
        else:
            for r in _regions_of(side, o):
                info = side.inputs.regions[r]
                vals.append(SeqV(out.post[r], u64(0), info.size, info.elem.bits, info.elem.signed))
    return vals


def _regions_of(side: Side, param: str) -> list:
    """Memory regions behind pointer parameter `param` (one per leaf field for structs)."""
    return [r for r, info in side.inputs.regions.items() if info.param == param]


def _obs_eq(cx, s1: Side, o1: Outcome, s2: Side, o2: Outcome, obs: list):
    """Equal observable effects. The return value must be equal; for memory, a location
    matters only if the call changed it in either run, and then both runs must leave the
    same value there. (Memory the function does not touch is the caller's own knowledge,
    not information the target result has to carry — e.g. `*pos` left unchanged.)"""
    cs = []
    for o in obs:
        if o == "ret":
            cs.append(val_eq(o1.value, o2.value, cx.N))
            continue
        for r in _regions_of(s1, o):
            a1, a2 = s1.inputs.regions[r], s2.inputs.regions[r]
            for i in range(cx.N):
                iv = u64(i)
                in1, in2 = z3.ULT(iv, a1.size), z3.ULT(iv, a2.size)
                pre1, post1 = z3.Select(s1.inputs.mem[r], iv), z3.Select(o1.post[r], iv)
                pre2, post2 = z3.Select(s2.inputs.mem[r], iv), z3.Select(o2.post[r], iv)
                changed = z3.Or(z3.And(in1, post1 != pre1), z3.And(in2, post2 != pre2))
                cs.append(z3.Implies(changed, z3.And(in1, in2, post1 == post2)))
    return z3.And(cs) if cs else z3.BoolVal(True)


def _shared_callbacks(cx, s1: Side, fname: str) -> dict:
    """Callback and context arguments of the first copy, to reuse in the second one: a
    Closure(f, ctx) can only be compared by identity, so two copies are given the same
    callback (equal closures), never two unrelated uninterpreted functions."""
    from .types import CFunPtr, CVoid
    return {n: s1.inputs.args[n] for n, t in cx.prog[fname].params
            if isinstance(t, CFunPtr) or (isinstance(t, CPtr) and isinstance(t.elem, CVoid))}


def check_d(cx: Context) -> list[Finding]:
    out = []
    for ep in cx.project.entry_points:
        obs = cx.project.observations.get(ep, ["ret"])
        m = cx.contracts.get(ep)
        if m is None:
            continue
        out.append(_memo(cx, "D", ep, [ep], lambda ep=ep, obs=obs, m=m: _d_entry(cx, ep, obs, m)))
        # (internal) every callee's beta must keep what the rest of the entry point observes
        for callee, k in _call_sites(cx, ep):
            mf = cx.contracts.get(callee)
            if mf is None:
                continue
            check = _cut_check_effects if any(isinstance(t, CPtr) for _, t in cx.prog[callee].params) else _cut_check
            out.append(_memo(cx, "D", f"{callee}@{ep}#{k}", [callee, ep],
                             lambda callee=callee, k=k, mf=mf, ep=ep, obs=obs, m=m, check=check:
                             check(cx, ep, obs, callee, k, mf, m)))
    return out


def _d_entry(cx: Context, ep: str, obs: list, m) -> Finding:
    if True:
        # (entry) the entry point's own mapping must not merge observably different outcomes
        s1 = Side(cx, ep, "e1.")
        s2 = Side(cx, ep, "e2.", args=_shared_callbacks(cx, s1, ep))
        D1, D2 = s1.domain(m), s2.domain(m)
        cex = None
        for p1 in [p for p in s1.paths(D1, _run_entry(cx, s1)) if p.outcome.kind == "ret"]:
            for p2 in [p for p in s2.paths(D2, _run_entry(cx, s2)) if p.outcome.kind == "ret"]:
                b1, b2 = s1.beta(m, p1.outcome), s2.beta(m, p2.outcome)
                o1, o2 = _observations(cx, s1, p1.outcome, obs), _observations(cx, s2, p2.outcome, obs)
                mdl = _solve(D1, D2, p1.cond, p2.cond, _eqs(b1, b2, cx.N),
                             z3.Not(_obs_eq(cx, s1, p1.outcome, s2, p2.outcome, obs)))
                if mdl is not None:
                    cex = {"x1": s1.describe(mdl), "x2": s2.describe(mdl), "beta (equal)": _show(b1, mdl),
                           "observations x1": _show(o1, mdl), "observations x2": _show(o2, mdl)}
                    break
            if cex:
                break
        ob = f"beta_{ep} keeps every observation of {ep} ({', '.join(obs)})"
        return Finding("D", ep, cex is None, ob, "" if cex is None else
                       f"beta_{ep} merges outcomes that the outside world can tell apart", cex,
                       [] if cex is None else [ep], exhaustive=cex is None and cx.exhaustive(ep))


def _call_sites(cx, ep):
    counts = {}
    sites = []
    for c in cx.project.calls.get(ep, []):
        if c in cx.prog.functions:
            sites.append((c, counts.get(c, 0)))
            counts[c] = counts.get(c, 0) + 1
    return sites


def _cut_check(cx, ep, obs, callee, k, mf, m_ep) -> Finding:
    side = Side(cx, ep, "")
    D = side.domain(m_ep)
    alt = Side(cx, callee, "alt.")
    Dalt = alt.domain(mf)
    alt_args = [alt.inputs.args[n] for n, _ in alt.fn.params]
    runs1 = [p for p in side.paths(z3.And(D, Dalt), _run_entry(cx, side, cut=(callee, k))) if p.outcome.kind == "ret"]
    runs2 = [p for p in side.paths(z3.And(D, Dalt), _run_entry(cx, side, cut=(callee, k), replacement=alt_args))
             if p.outcome.kind == "ret"]
    ob = (f"beta_{callee} at call #{k + 1} in {ep}: equal target values => equal observations of {ep}")
    for p1 in runs1:
        if p1.outcome.captured is None:
            continue
        args1, v1 = p1.outcome.captured
        b1 = _beta_at(cx, callee, mf, args1, v1)
        o1 = _observations(cx, side, p1.outcome, obs)
        for p2 in runs2:
            if p2.outcome.captured is None:
                continue
            args2, v2 = p2.outcome.captured
            b2 = _beta_at(cx, callee, mf, args2, v2)
            o2 = _observations(cx, side, p2.outcome, obs)
            mdl = _solve(D, Dalt, p1.cond, p2.cond, val_eq(b1, b2, cx.N),
                         z3.Not(_obs_eq(cx, side, p1.outcome, side, p2.outcome, obs)))
            if mdl is not None:
                cex = {f"{ep} inputs": side.describe(mdl),
                       f"{callee} result v1 (actual)": _show([v1], mdl),
                       f"{callee} result v2 (from {callee}{tuple(_show([a], mdl) for a in args2)})": _show([v2], mdl),
                       f"beta_{callee}(v1) = beta_{callee}(v2)": _show([b1], mdl),
                       f"observations with v1": _show(o1, mdl), f"observations with v2": _show(o2, mdl)}
                return Finding("D", f"{callee}@{ep}", False, ob,
                               f"beta_{callee} erases information that {ep} later makes observable", cex, [callee])
    return Finding("D", f"{callee}@{ep}", True, ob, exhaustive=cx.exhaustive(ep, callee))


def _beta_transition(cx, fname, m, args, ret, pre, post, regions):
    """(beta values, callee precondition) of `fname` for one captured transition."""
    fn = cx.prog[fname]
    inputs = CInputs(fn, {n: a for (n, _), a in zip(fn.params, args)}, pre, regions, [], "cut.")
    ev = TermEval(inputs, cx.N, pre_mem=pre, post_mem=post, ret=ret)
    vals = [ev.ev(m.gamma_ret, None)] + [ev.ev(t, None) for t in m.gamma_post.values()]
    return vals, z3.And([ev.pred(p, "pre") for p in m.domain] or [z3.BoolVal(True)])


def _cut_check_effects(cx, ep, obs, callee, k, mf, m_ep) -> Finding:
    """D-cut for a callee with pointer parameters: replace the call's whole transition (return
    value and memory effect) by another one the callee could make. If the callee's beta (its
    result and `&mut` post-states) cannot tell the two apart but the entry point's observations
    can, the callee's interface drops an effect the caller later observes (e.g. a write through
    a parameter the Rust interface takes as `&T`)."""
    side = Side(cx, ep, "")
    D = side.domain(m_ep)
    alt = Side(cx, callee, "alt.")
    alt_args = [alt.inputs.args.get(n) for n, _ in alt.fn.params]
    runs1 = [p for p in side.paths(D, _run_entry(cx, side, cut=(callee, k), effects=True)) if p.outcome.kind == "ret"]
    runs2 = [p for p in side.paths(D, _run_entry(cx, side, cut=(callee, k), replacement=alt_args, effects=True))
             if p.outcome.kind == "ret"]
    ob = (f"beta_{callee} at call #{k + 1} in {ep} keeps its effects: equal target transitions => "
          f"equal observations of {ep}")
    for p1 in runs1:
        if p1.outcome.captured is None:
            continue
        b1, d1 = _beta_transition(cx, callee, mf, *p1.outcome.captured, p1.outcome.regions)
        o1 = _observations(cx, side, p1.outcome, obs)
        for p2 in runs2:
            if p2.outcome.captured is None:
                continue
            b2, d2 = _beta_transition(cx, callee, mf, *p2.outcome.captured, p2.outcome.regions)
            o2 = _observations(cx, side, p2.outcome, obs)
            mdl = _solve(D, p1.cond, p2.cond, d1, d2, _eqs(b1, b2, cx.N),
                         z3.Not(_obs_eq(cx, side, p1.outcome, side, p2.outcome, obs)))
            if mdl is not None:
                cex = {f"{ep} inputs": side.describe(mdl),
                       f"beta_{callee} (equal)": _show(b1, mdl),
                       f"observations with {callee}'s actual effect": _show(o1, mdl),
                       f"observations with another effect of {callee}": _show(o2, mdl)}
                return Finding("D", f"{callee}@{ep}", False, ob,
                               f"beta_{callee} drops an effect of {callee} (its result or a write through a "
                               f"pointer) that {ep} later makes observable", cex, [callee])
    return Finding("D", f"{callee}@{ep}", True, ob, exhaustive=cx.exhaustive(ep, callee))


def _beta_at(cx, fname, m, args, ret):
    fn = cx.prog[fname]
    base = make_c_inputs(fn, cx.N, "cut.")
    inputs = CInputs(fn, {n: a for (n, _), a in zip(fn.params, args)}, base.mem, base.regions, base.bounds, "cut.")
    return TermEval(inputs, cx.N, post_mem=base.mem, ret=ret).ev(m.gamma_ret, None)


# --------------------------------------------------------------- driver


CHECKS = {"A": check_a, "B": check_b, "C": check_c, "D": check_d}


def run_checks(project: Project, state: MigrationState, which: str = "ABCD") -> list[Finding]:
    """Run the selected checks, record counterexamples, and update mapping statuses."""
    from .state import EdgeState
    for e in project.edges:
        state.edges.setdefault(e.key(), EdgeState(e.key(), e.producer, e.consumer, e.param, e.caller))
    cx = Context(project, state)
    findings = []
    for c in which:
        if c != "A" and any(not f.ok and f.check == "A" and f.subject in cx.contracts for f in findings):
            # an ill-typed contract cannot be evaluated; drop it from later checks
            for f in findings:
                if f.check == "A" and not f.ok:
                    for a in f.affected:
                        cx.contracts.pop(a, None)
        findings += CHECKS[c](cx)
    _record(state, findings)
    return findings


def _record(state: MigrationState, findings: list[Finding]):
    failed = {}
    for f in findings:
        if not f.ok:
            for a in f.affected:
                failed.setdefault(a, []).append(f)
            state.counterexamples.append(CounterexampleState(
                f"cex{len(state.counterexamples) + 1}", f.check, f.obligation, f.counterexample or {},
                {"detail": f.detail}, list(f.affected), "open", state.round))
    involved = {}
    for f in findings:
        for name in _subjects(f, state):
            involved.setdefault(name, []).append(f)
    for name, fs in state.functions.items():
        if fs.frozen:
            continue
        if name in failed:
            fs.mapping_status = "falsified"
            fs.status_reason = "; ".join(f"check {f.check}: {f.detail or f.obligation}" for f in failed[name])
        elif fs.contract is not None:
            mine = involved.get(name, [])
            timeouts = [f for f in mine if f.timed_out or f.unsupported]
            certified = mine and all(f.exhaustive for f in mine)
            if timeouts:
                fs.mapping_status = "inconclusive"
                fs.status_reason = "no counterexample, but undecided: " + "; ".join(
                    f"check {f.check} {f.subject} {'unsupported C' if f.unsupported else 'timed out'}"
                    for f in timeouts)
            else:
                fs.mapping_status = "certified" if certified else "validated"
                fs.status_reason = ("all checks exhaustive (loop-free, no array inputs)" if certified else
                                    "survived bounded falsification")


def _subjects(f: Finding, state) -> list[str]:
    subj = f.subject
    if "->" in subj:
        prod, rest = subj.split("->", 1)
        return [prod, rest.split(".", 1)[0]]
    if "@" in subj:
        return [subj.split("@")[0]]
    return [subj] if subj in state.functions else []

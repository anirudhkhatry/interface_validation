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
  E  conversions on flow sites (`conversions.py`, the note's eq. (2)):  c(beta_f(v)) = alpha_g(v),
     construction of c when none is given, and fan-in across producers of one consumer parameter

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

from . import deadline, dsl, replay
from .cfront import (NULLS, CInputs, CInterp, CUnsupported, UBSignal, describe_c_input, field_region, field_type,
                     has_pointer_fields, leaf_paths, make_c_inputs, pointer_values)
from .engine import Outcome, explore
from .project import Edge, Project
from .semantics import EvalError, TermEval
from .state import CounterexampleState, MigrationState
from .syntax import SyntaxError_, parse_struct_decls
from .types import CInt, CPtr, RRef, RUnit
from .values import FunV, IntV, OpaqueV, PtrV, SeqV, StructV, UnitV, concretize, u64, val_eq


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
    proved: bool = False      # exhaustive by an unbounded proof (product program), not by enumeration
    vacuous: bool = False     # the domain admits no defined execution: every obligation holds trivially
    vacuous_bound: bool = False   # ... none within the bound N: the bounded evidence is empty
    confirmed: bool | None = None  # counterexample replayed on the compiled C (replay.py): None = not replayed
    replay: str = ""               # what the native replay found
    witness: object = field(default=None, repr=False, compare=False)   # replay.Witness of the counterexample

    @property
    def verdict(self) -> str:
        """counterexample | vacuous | valid | timeout | unsupported (the C code leaves the
        supported subset) | unchecked (no defined execution within the bound)"""
        if not self.ok:
            return "vacuous" if self.vacuous else "counterexample"
        if self.unsupported:
            return "unsupported"
        if self.vacuous_bound:
            return "unchecked"
        return "timeout" if self.timed_out else "valid"

    def __str__(self):
        tag = {"counterexample": "FAIL", "vacuous": "VACUOUS", "timeout": "TIMEOUT", "valid": "PASS",
               "unsupported": "UNSUPPORTED", "unchecked": "UNCHECKED"}[self.verdict]
        head = f"[{self.check}] {tag} {self.subject}: {self.obligation}"
        if self.detail:
            head += f"\n      {self.detail}"
        if self.counterexample:
            for k, v in self.counterexample.items():
                head += f"\n      {k}: {v}"
        if self.replay and not self.ok:
            head += f"\n      native replay: {self.replay}"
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

    def ev(self, post=None, ret=None, regions=None) -> TermEval:
        return TermEval(self.inputs, self.ctx.N, post_mem=post, ret=ret, regions=regions)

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
        ev = self.ev(post=out.post, ret=out.value, regions=getattr(out, "regions", None))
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
                                         for p, t in fn.params) or any(has_pointer_fields(t.elem if isinstance(t, CPtr) else t)
                                                       for _, t in fn.params):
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


def _solve_cex(cx, sides, *fs):
    """`_solve` for a counterexample query: a found model is re-solved once for a readable
    witness (small, non-zero inputs of the copies `sides`; same constraints, same verdict)."""
    mdl = _solve(*fs)
    return replay.readable(fs, mdl, [s.inputs for s in sides], cx.N) if mdl is not None else None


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
    except (TypeError, KeyError, ValueError, AttributeError, EvalError) as e:  # ill-shaped contract values
        # a contract term or C construct the tool cannot evaluate: undecided, never a refutation
        return Finding(kind, subject, True, "contract can be evaluated", f"unsupported (evaluation failed: "
                       f"{type(e).__name__}: {e})", affected=list(deps), unsupported=True)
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
        nonvac = _memo(cx, "A1", name, [name], lambda name=name: _a_nonvacuous(cx, name))
        out.append(nonvac)
        if nonvac.vacuous:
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


def _a_nonvacuous(cx: Context, name: str) -> Finding:
    """Non-vacuity: D admits at least one defined execution of the C function.

    Every two-run obligation (B, C, D) has a hypothesis that holds when both runs are the same
    input (alpha(x) = alpha(x), beta(v) = beta(v)), so it is satisfiable exactly when D is.
    If D admits no input, all of them pass trivially and say nothing. Two cases:
      * D is unsatisfiable for every input size: the contract is vacuous (a failure; the
        conflicting `requires` clauses, an unsat core, go to the repair);
      * D is satisfiable, but no defined execution fits the bound (arrays <= N, loops <= N+2):
        the bounded checks are empty, so the function stays `inconclusive` unless proved."""
    from . import product
    from .syntax import print_term
    m = cx.contracts[name]
    ob = "requires admits at least one defined execution (non-vacuity)"
    clauses = list(_conjuncts(m.domain))
    try:
        inp = product.unbounded_inputs(cx.prog[name], "nv.")
        ev = TermEval(inp, None)
        preds = [ev.pred(c, "pre") for c in clauses]
    except (CUnsupported, TypeError, KeyError, ValueError, z3.Z3Exception):
        preds = None
    if preds:
        s = z3.Solver()
        s.set("timeout", deadline.ms_left(SOLVER_TIMEOUT_MS))
        lits = [z3.Bool(f"requires!{i}") for i in range(len(preds))]
        for lit_, p in zip(lits, preds):
            s.add(z3.Implies(lit_, p))
        if s.check(*lits) == z3.unsat:
            core = {str(c) for c in s.unsat_core()}
            bad = [print_term(c) for lit_, c in zip(lits, clauses) if str(lit_) in core]
            return Finding("A", name, False, ob,
                           f"requires is unsatisfiable: {' && '.join(bad)} cannot hold together, so every "
                           "check would pass trivially", {"conflicting requires": bad}, [name], vacuous=True)
    s = Side(cx, name, "")
    D = s.domain(m)
    paths = s.paths(D)
    for p in paths:
        if p.outcome.kind in ("ret", "ub") and _solve(D, p.cond) is not None:
            return Finding("A", name, True, ob, exhaustive=True)   # (a ub-only domain is check A2's failure)
    return Finding("A", name, True, ob,
                   f"no execution admitted by requires fits the bound (arrays <= {cx.N} elements, loops <= "
                   f"{cx.loop_cap} iterations): the bounded checks are empty; raise N or prove unboundedly",
                   vacuous_bound=True)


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
        mdl = _solve_cex(cx, [s], D, z3.Not(cond))
        if mdl is not None:
            return Finding("A", name, False, "alpha reads only memory that D makes valid", msg,
                           {"x": s.describe(mdl)}, [name], witness=replay.Witness(mdl, [], lambda c=cond: z3.Not(c)))
    paths = s.paths(D)
    for p in paths:
        if p.outcome.kind == "ub":
            # the C behaviour is undefined on an input the contract admits: no oracle exists
            mdl = _solve_cex(cx, [s], D, p.cond)
            if mdl is not None:
                return Finding("A", name, False, "D excludes undefined behaviour of the C function",
                               f"C execution is undefined ({p.outcome.msg}); strengthen `requires`",
                               {"x": s.describe(mdl)}, [name],
                               witness=replay.Witness(mdl, [(name, s.inputs)], lambda o: z3.BoolVal(True), "ub"))
    for p in paths:
        if p.outcome.kind != "ret":
            continue
        gev = s.ev(post=p.outcome.post, ret=p.outcome.value, regions=getattr(p.outcome, "regions", None))
        gev.ev(m.gamma_ret, None)
        for t in m.gamma_post.values():
            gev.ev(t, None)
        obls = [(o, gev.pred(o, None)) for o in m.obligations]
        for cond, msg in gev.side:
            mdl = _solve_cex(cx, [s], D, p.cond, z3.Not(cond))
            if mdl is not None:
                return Finding("A", name, False, "beta reads only memory that D makes valid", msg,
                               {"x": s.describe(mdl)}, [name],
                               witness=replay.Witness(mdl, [(name, s.inputs)], lambda o: _beta_invalid(s, m, o)))
        for o, f in obls:
            mdl = _solve_cex(cx, [s], D, p.cond, z3.Not(f))
            if mdl is not None:
                return Finding("A", name, False, f"obligation holds on every C transition: {print_term(o)}",
                               "the C function violates the contract's transition obligation",
                               {"x": s.describe(mdl)}, [name],
                               witness=replay.Witness(mdl, [(name, s.inputs)],
                                                      lambda out, o=o: z3.Not(s.ev(post=out.post, ret=out.value).pred(o, None))))
    bound = any(p.outcome.kind == "bound" for p in paths)
    f = Finding("A", name, True, "alpha/beta read only valid memory; obligations hold",
                exhaustive=not bound and cx.exhaustive(name))
    if not f.exhaustive:
        r = _summary(cx, name)
        if r.proved:
            f.exhaustive = f.proved = True
            f.detail = "proved for all input sizes (single-run invariant" + (
                f": {', '.join(r.invariant)}" if r.invariant else "") + ")"
        else:
            f.detail = f"bounded only; unbounded proof failed: {r.reason}"
    return f


def _beta_invalid(s: Side, m, out) -> object:
    """beta, evaluated on outcome `out`, reads memory that D does not make valid."""
    gev = s.ev(post=out.post, ret=out.value)
    gev.ev(m.gamma_ret, None)
    for t in m.gamma_post.values():
        gev.ev(t, None)
    return z3.Or([z3.Not(c) for c, _ in gev.side] or [z3.BoolVal(False)])


def _summary(cx: Context, name: str):
    """The contract's obligations proved for every input size (`summaries.py`), cached per contract."""
    from dataclasses import asdict
    from . import summaries
    from .syntax import parse_term
    c = cx.state.functions[name].contract
    # keyed on the contract actually checked (the assumption report checks weakened ones)
    key = (name, json.dumps(asdict(c), sort_keys=True), cx.contracts[name].pretty(), cx.N, cx.state.types)
    cache = cx.project.__dict__.setdefault("_summary_cache", {})
    if key not in cache:
        cache[key] = None    # in progress: a recursive call finds no summary for itself
        props = []
        for text in getattr(c, "invariants", None) or []:
            try:
                props.append((text, parse_term(text, cx.structs)))
            except SyntaxError_:
                pass                 # reported when the contract is installed
        with deadline.fresh(SUMMARY_TIMEOUT_S):   # cached, so it must not depend on the caller's budget left
            cache[key] = summaries.prove(cx.prog, name, cx.contracts[name], cx.loop_cap,
                                         callee=lambda c: _proved_contract(cx, c), proposals=props,
                                         callee_terminates=lambda c: _summary(cx, c).terminates)
    return cache[key] or summaries.SummaryResult(False, reason="recursive summary")


SUMMARY_TIMEOUT_S = 120.0      # budget for one function's unbounded summary proof (its own, not a finding's)


def _proved_contract(cx: Context, name: str):
    """The contract of `name` if its summary is proved for all input sizes (for callers)."""
    if name not in cx.contracts or cx.state.functions.get(name) is None:
        return None
    r = _summary(cx, name)
    return cx.contracts[name] if r.proved else None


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
    model, wit = None, None
    if same_type:
        model, wit = _edge_query(cx, e, identity=True)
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
                       counterexample=model, affected=[e.producer, e.consumer],
                       witness=wit if model else replay.Witness(None, note="types differ: no witness"))
    return Finding("A", e.key(), True, "adapter required (existence: check C)", why)


def _target_param(cx, e: Edge) -> str | None:
    """The Rust parameter whose alpha reads the consumer's C parameter `e.param`."""
    m = cx.contracts[e.consumer]
    for rp, t in m.alpha.items():
        if e.param in dsl.free_vars(t):
            return rp
    return None


def _returned_blocks(side: Side, out: Outcome):
    """(mem, regions) of the regions an outcome created (heap blocks a returned value can
    point to), as they are after the call: what the consumer of the value reads."""
    regions = {k: r for k, r in (getattr(out, "regions", None) or {}).items()
               if k not in side.inputs.regions and not k.startswith("@") and k in out.post}
    return {k: out.post[k] for k in regions}, regions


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
    shared = Side(cx, e.consumer, "g.")

    def g_side(side, out):
        gs = Side(cx, e.consumer, "g.", args={e.param: out.value})
        heap = _returned_blocks(side, out)
        gs.inputs = CInputs(gs.inputs.fn, gs.inputs.args, {**shared.inputs.mem, **heap[0]},
                            {**shared.inputs.regions, **heap[1]}, shared.inputs.bounds, "g.")
        return gs
    g_sides = [[g_side(c, p.outcome) for p in paths] for c, paths in zip(copies, path_sets)]
    names = [n for n, _ in cx.sigs[e.consumer].params]
    k = names.index(rp)
    sig_g = cx.sigs[e.consumer]
    if identity:
        (c,), (paths,), (D,) = copies, path_sets, Ds
        for p, gs in zip(paths, g_sides[0]):
            bf = c.beta(mf, p.outcome)[0]
            ag = gs.alpha(mg, sig_g)[k]
            m = _solve_cex(cx, [c, shared], D, gs.domain(mg), p.cond, z3.Not(val_eq(bf, ag, cx.N)))
            if m is not None:
                claim = lambda o: z3.And(g_side(c, o).domain(mg),
                                         z3.Not(val_eq(c.beta(mf, o)[0], g_side(c, o).alpha(mg, sig_g)[k], cx.N)))
                return ({"source value at the edge": _show([p.outcome.value], m),
                         f"beta_{e.producer}(v)": _show([bf], m), f"alpha_{e.consumer}(v)": _show([ag], m)},
                        replay.Witness(m, [(e.producer, c.inputs)], claim))
        return None, None
    for p1, g1 in zip(path_sets[0], g_sides[0]):
        b1 = copies[0].beta(mf, p1.outcome)[0]
        a1 = g1.alpha(mg, sig_g)[k]
        for p2, g2 in zip(path_sets[1], g_sides[1]):
            b2 = copies[1].beta(mf, p2.outcome)[0]
            a2 = g2.alpha(mg, sig_g)[k]
            m = _solve_cex(cx, copies + [shared], Ds[0], Ds[1], g1.domain(mg), g2.domain(mg), p1.cond, p2.cond,
                           val_eq(b1, b2, cx.N), z3.Not(val_eq(a1, a2, cx.N)))
            if m is not None:
                def claim(o1, o2):
                    g1_, g2_ = g_side(copies[0], o1), g_side(copies[1], o2)
                    return z3.And(g1_.domain(mg), g2_.domain(mg),
                                  val_eq(copies[0].beta(mf, o1)[0], copies[1].beta(mf, o2)[0], cx.N),
                                  z3.Not(val_eq(g1_.alpha(mg, sig_g)[k], g2_.alpha(mg, sig_g)[k], cx.N)))
                return ({"v1": _show([p1.outcome.value], m), "v2": _show([p2.outcome.value], m),
                         f"beta_{e.producer}(v1) = beta_{e.producer}(v2)": _show([b1], m),
                         f"alpha_{e.consumer}(v1)": _show([a1], m), f"alpha_{e.consumer}(v2)": _show([a2], m)},
                        replay.Witness(m, [(e.producer, copies[0].inputs), (e.producer, copies[1].inputs)], claim))
    return None, None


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
                mdl = _solve_cex(cx, [s1, s2], D1, D2, same_in, p1.cond, p2.cond, z3.Not(_eqs(b1, b2, cx.N)))
                if mdl is not None:
                    found = {"x1": s1.describe(mdl), "x2": s2.describe(mdl),
                             "alpha(x1) = alpha(x2)": _show(a1, mdl),
                             "beta(x1, f(x1))": _show(b1, mdl), "beta(x2, f(x2))": _show(b2, mdl)}
                    wit = replay.Witness(mdl, [(name, s1.inputs), (name, s2.inputs)], lambda o1, o2: z3.And(
                        same_in, z3.Not(_eqs(s1.beta(m, o1), s2.beta(m, o2), cx.N))))
                    break
            if found:
                break
        ob = "alpha(x1) = alpha(x2) => beta(x1, f(x1)) = beta(x2, f(x2))"
        if found:
            return Finding("B", name, False, ob, "the target function cannot exist: two source inputs "
                           "collapse to the same target input but require different target outputs",
                           found, [name], witness=wit)
        f = Finding("B", name, True, ob, exhaustive=not bound and cx.exhaustive(name))
        if not f.exhaustive:
            _try_prove(cx, f, name, lambda e1, e2: _eqs([v for v in _alpha_u(cx, m, name, e1) if not _opaque(v)],
                                                         [v for v in _alpha_u(cx, m, name, e2) if not _opaque(v)], None),
                       lambda e1, o1, e2, o2: _eqs(_beta_u(cx, m, e1, o1), _beta_u(cx, m, e2, o2), None), m)
        if not f.exhaustive:
            _b_by_summaries(cx, f, name, m)
        return f


def _b_by_summaries(cx: Context, f: Finding, name: str, m) -> None:
    """Check B from the function's proved summary instead of its code (the note's main route):

        D(x1) ∧ D(x2) ∧ alpha(x1) = alpha(x2) ∧ Obl(x1, r1, post1) ∧ Obl(x2, r2, post2)
            ⇒ beta(x1, r1, post1) = beta(x2, r2, post2)

    where r_i, post_i are fresh (any outcome the summary allows). Needs no alignment of the
    two runs, so it covers mappings like Strip under which they loop a different number of times."""
    def rel(ins, outs, evs):
        a = [[v for v in _alpha_u(cx, m, name, ev) if not _opaque(v)] for ev in evs]
        b = [_beta_u(cx, m, inp, o) for inp, o in zip(ins, outs)]
        return _eqs(a[0], a[1], None), _eqs(b[0], b[1], None)
    _by_summaries(cx, f, name, m, rel)


def _d_by_summaries(cx: Context, f: Finding, ep: str, m, obs: list, saved=None) -> None:
    """Check D at an entry point from its proved summary:
        D(x1) ∧ D(x2) ∧ Obl(x1, o1) ∧ Obl(x2, o2) ∧ beta(o1) = beta(o2) [∧ s(x1) = s(x2)]  ⇒  Obs(o1) = Obs(o2)."""
    from . import adequacy

    def rel(ins, outs, evs):
        b = [_beta_u(cx, m, inp, o) for inp, o in zip(ins, outs)]
        hyp = _eqs(b[0], b[1], None)
        if saved:
            hyp = z3.And(hyp, adequacy.saved_eq(saved, evs[0], evs[1], None))
        return hyp, _obs_eq(cx, _InputsSide(ins[0]), outs[0], _InputsSide(ins[1]), outs[1],
                            obs, N=None, strict=m if saved is not None else None)
    _by_summaries(cx, f, ep, m, rel)


def _by_summaries(cx: Context, f: Finding, name: str, m, rel) -> None:
    """Decide a two-run obligation `hyp ⇒ goal` (rel(inputs, outcomes, evals) -> (hyp, goal)) over
    two arbitrary outcomes constrained only by the contract's obligations. Sound when the
    obligations hold on every terminating execution, which `summaries.prove` established for
    all input sizes; on success the finding becomes exhaustive (proved)."""
    from . import product, spec
    from .types import CFunPtr, CVoid
    r = _summary(cx, name)
    if not m.obligations:
        return
    if not r.obligations:
        f.detail += f" (summary route: the obligations are not proved for all sizes: {r.reason})"
        return
    fn = cx.prog[name]
    try:
        ins = [product.unbounded_inputs(fn, t) for t in ("sb1.", "sb2.")]
        for n, t in fn.params:   # callbacks are shared between the copies, as in the bounded check
            if isinstance(t, CFunPtr) or (isinstance(t, CPtr) and isinstance(t.elem, CVoid)):
                ins[1].args[n] = ins[0].args[n]
        outs = [_fresh_outcome(fn, inp, tag) for inp, tag in zip(ins, ("sb1.", "sb2."))]
        evs = [TermEval(inp, None) for inp in ins]
        D = [z3.And([ev.pred(d, "pre") for d in m.domain] or [z3.BoolVal(True)]) for ev in evs]
        obl = [z3.And([TermEval(inp, None, post_mem=o.post, ret=o.value).pred(ob, None) for ob in m.obligations])
               for inp, o in zip(ins, outs)]
        hyp, goal = rel(ins, outs, evs)
        fs = [D[0], D[1], obl[0], obl[1], hyp, z3.Not(goal)]
        s = z3.Solver()
        s.set("timeout", deadline.ms_left(SOLVER_TIMEOUT_MS))
        s.add(*fs, *spec.instances(fs))
        res = s.check()
    except (deadline.Timeout, CUnsupported, z3.Z3Exception, KeyError, TypeError, ValueError) as e:
        f.detail += f" (summary route not finished: {type(e).__name__})"
        return
    if res != z3.unsat:
        f.detail += f" (summary route: {'counterexample to the summary-level query' if res == z3.sat else 'undecided'})"
    else:
        f.exhaustive = f.proved = True
        f.detail = ("proved for all input sizes from the summary " +
                    "; ".join(dsl.pretty(o) for o in m.obligations) +
                    (f" (invariant: {', '.join(r.invariant)})" if r.invariant else ""))


def _fresh_outcome(fn, inputs, tag: str) -> Outcome:
    """An arbitrary outcome of `fn`: a fresh return value and fresh post-state memory."""
    from .cfront import PointerInputs, sym_struct
    from .types import CStruct, CVoid
    t = fn.ret
    if isinstance(t, CInt):
        ret = IntV(z3.BitVec(f"{tag}ret", t.bits), t.bits, t.signed)
    elif isinstance(t, CStruct):   # pointer fields: a fresh block each (in the outcome's memory)
        ret = sym_struct(t, f"{tag}ret", PointerInputs(inputs.mem, inputs.regions, [], None, tag), f"{tag}ret")
    elif isinstance(t, CVoid):
        ret = UnitV()
    else:
        raise CUnsupported(f"return type {t}")
    post = {k: z3.Const(f"{tag}post!{k}", a.sort()) for k, a in inputs.mem.items()}
    return Outcome("ret", ret, post=post)


# ---------------------------------------------------------- unbounded proofs


def _alpha_u(cx, m, name, ev):
    return [ev.ev(m.alpha[n], "pre") for n, _ in cx.sigs[name].params]


def _beta_u(cx, m, inputs, out):
    ev = TermEval(inputs, None, post_mem=out.post, ret=out.value, regions=getattr(out, "regions", None))
    return [ev.ev(m.gamma_ret, None)] + [ev.ev(t, None) for t in m.gamma_post.values()]


class _InputsSide:
    """Just enough of a `Side` for `_obs_eq` / `_regions_of`: the copy's inputs."""

    def __init__(self, inputs):
        self.inputs = inputs


def _try_prove(cx, f: "Finding", fname: str, pre, post, m) -> None:
    """Upgrade a bounded `valid` finding to an unbounded proof with a lockstep product program
    (`product.py`). On success the finding becomes exhaustive (so the function can be
    `certified`) and records the invariant; on failure, unsupported C or timeout it is left
    exactly as the bounded check produced it.

    pre(ev1, ev2): z3 over both copies' inputs (TermEvals at the pre-state);
    post(in1, o1, in2, o2): z3 over two `ret` outcomes."""
    from . import product
    from .types import CFunPtr, CVoid
    fn = cx.prog[fname]
    if _try_product_ir(cx, f, fname, pre, post, m):
        return
    shape = product.single_loop(cx.prog, fname)
    if shape is None:
        if product._loops(fn.body) or product._callee_loops(cx.prog, fname, set()):
            if getattr(f, "_product_reason", ""):
                f.detail = f"bounded only; unbounded proof failed: {f._product_reason}"
            return                                   # several / nested loops: product_ir only
        shape = product.LoopShape(None, object(), set())   # loop-free: matches no loop
    try:
        in1 = product.unbounded_inputs(fn, "u1.")
        in2 = product.unbounded_inputs(fn, "u2.")
        for n, t in fn.params:   # callbacks are shared between the copies, as in the bounded check
            if isinstance(t, CFunPtr) or (isinstance(t, CPtr) and isinstance(t.elem, CVoid)):
                in2.args[n] = in1.args[n]
        ev1, ev2 = TermEval(in1, None), TermEval(in2, None)
        dom = lambda ev: z3.And([ev.pred(p, "pre") for p in m.domain] or [z3.BoolVal(True)])
        r = product.prove_lockstep(cx.prog, fname, in1, in2, shape, pre(ev1, ev2),
                                   lambda o1, o2: post(in1, o1, in2, o2), dom(ev1), dom(ev2),
                                   loop_cap=cx.loop_cap)
    except (deadline.Timeout, CUnsupported, z3.Z3Exception, KeyError, TypeError, ValueError) as e:
        f.detail = (f.detail + " " if f.detail else "") + f"(unbounded proof not attempted/finished: {type(e).__name__})"
        return
    if r.proved:
        f.exhaustive = True
        f.proved = True
        f.detail = "proved for all input sizes (product program" + (
            f"; invariant: {', '.join(r.invariant)}" if r.invariant else "") + ")"
    else:
        f.detail = f"bounded only; unbounded proof failed: {r.reason}" + (
            f" (aligned product: {f._product_reason})" if getattr(f, "_product_reason", "") else "")


PRODUCT_TIMEOUT_S = 15.0     # share of a finding's budget for the aligned product (the rest: fallbacks)


def _try_product_ir(cx, f: "Finding", fname: str, pre, post, m) -> bool:
    """The explicit aligned product (`product_ir.py`: any number of loops, a copy iterating alone
    at a loop head, callees with loops through their proved summaries). True if it proved the
    obligation (the finding is then exhaustive); otherwise the reason is kept in
    `f._product_reason` and the lockstep prover / summary route run as before."""
    from . import product, product_ir, summaries
    from .types import CFunPtr, CVoid
    fn = cx.prog[fname]
    callees = {}
    for c in sorted(summaries._called(cx.prog, fname, set())):
        if product._loops(cx.prog[c].body):
            cm = _proved_contract(cx, c)
            if cm is None:
                f._product_reason = f"callee {c} has a loop and no proved summary"
                return False
            callees[c] = cm
    try:
        with deadline.budget(PRODUCT_TIMEOUT_S):
            in1 = product.unbounded_inputs(fn, "u1.")
            in2 = product.unbounded_inputs(fn, "u2.")
            for n, t in fn.params:   # callbacks are shared between the copies, as in the bounded check
                if isinstance(t, CFunPtr) or (isinstance(t, CPtr) and isinstance(t.elem, CVoid)):
                    in2.args[n] = in1.args[n]
            ev1, ev2 = TermEval(in1, None), TermEval(in2, None)
            dom = lambda ev: z3.And([ev.pred(p, "pre") for p in m.domain] or [z3.BoolVal(True)])
            r = product_ir.prove(cx.prog, fname, in1, in2, pre(ev1, ev2),
                                 lambda o1, o2: post(in1, o1, in2, o2), dom(ev1), dom(ev2),
                                 loop_cap=cx.loop_cap, callees=callees)
    except (deadline.Timeout, CUnsupported, z3.Z3Exception, KeyError, TypeError, ValueError, RuntimeError) as e:
        f._product_reason = f"not finished: {type(e).__name__}"
        return False
    if not r.proved:
        f._product_reason = r.reason
        return False
    f.exhaustive = f.proved = True
    f.detail = (f"proved for all input sizes (product program; alignment: {r.alignment}"
                + (f"; invariant: {', '.join(r.invariant)}" if r.invariant else "") + ")")
    return True


def _opaque(v) -> bool:
    """Closures over a shared pure callback compare by identity only (both copies get the same
    one); closures over a stateful callback compare by the context state they own."""
    from .values import ClosureV
    return isinstance(v, ClosureV) and v.state is None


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
        cex, wit = _edge_query(cx, e, identity=False)
        if cex:
            return Finding("C", e.key(), False, ob, "no adapter can exist: the producer's target value "
                           "merges values the consumer's mapping distinguishes", cex, [e.producer, e.consumer],
                           witness=wit)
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
        call_args = [_keep_pointers(a, r) for a, r in zip(args, self.replacement)]
        bases = {p.region for a in args for _, p in pointer_values("", a) if p.region is not None} | \
            {a.region for a in args if isinstance(a, OpaqueV) and a.region is not None}
        bases |= {t for b in bases for t in self.field_targets(b)}
        keys = [k for k in self.mem if any(k == b or k.startswith(b + ".") for b in bases)
                and not k.endswith(NULLS) and k + NULLS not in self.mem]   # pointer fields: the caller's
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

    def wrote_range(self, region, off, count):
        wk = _WR + region
        if wk in self.mem:
            i = z3.BitVec("cut!w", 64)
            old = self.mem[wk]
            self.mem[wk] = z3.Lambda([i], z3.Or(old[i], z3.And(z3.UGE(i, off), z3.ULT(i, off + count))))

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


def _keep_pointers(actual, alt):
    """The alternative argument of a D-cut: the caller's own pointers (also inside structs),
    the alternative input's scalars. A stateful callback and its context are kept too (the
    context's state is then fresh, like the memory behind the pointers)."""
    if isinstance(actual, PtrV) or (isinstance(actual, OpaqueV) and actual.region is not None) or \
            (isinstance(actual, FunV) and actual.next is not None):
        return actual
    if isinstance(actual, StructV) and isinstance(alt, StructV):
        return StructV(actual.name, {f: _keep_pointers(v, alt.fields[f]) for f, v in actual.fields.items()})
    return alt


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
    return [r for r, info in side.inputs.regions.items()
            if info.param == param or info.param.startswith((param + ".", param + "->"))]


def _obs_eq(cx, s1: Side, o1: Outcome, s2: Side, o2: Outcome, obs: list, N="bounded", strict=None):
    """Equal observable effects. The return value must be equal; for memory, a location
    matters only if the call changed it in either run, and then both runs must leave the
    same value there. (Memory the function does not touch is the caller's own knowledge,
    not information the target result has to carry — e.g. `*pos` left unchanged.) That is
    the default saved state s(x) of `adequacy.py`. strict=m (the entry's contract; an explicit
    saved state, or none) compares every observed cell, (in₁ ∨ in₂) ⇒ in₁ ∧ in₂ ∧ post₁ = post₂,
    where in_k is i < n_k for `ValidRegion(p, n_k)` in m's requires (the part of *p the caller
    provides), else i < |region|."""
    if N == "bounded":
        N = cx.N
    cs = []
    for o in obs:
        if o == "ret":
            cs.append(val_eq(o1.value, o2.value, N))
            continue
        for r in _regions_of(s1, o):
            a1, a2 = s1.inputs.regions[r], s2.inputs.regions[r]
            idx = [u64(i) for i in range(N)] if N is not None else [z3.BitVec("obs!i", 64)]
            if strict is not None:
                from .adequacy import extent
                n1, n2 = extent(strict, s1.inputs, o), extent(strict, s2.inputs, o)
            for iv in idx:
                in1, in2 = z3.ULT(iv, a1.size), z3.ULT(iv, a2.size)
                if strict is not None:
                    in1 = in1 if n1 is None else z3.ULT(iv, n1)
                    in2 = in2 if n2 is None else z3.ULT(iv, n2)
                pre1, post1 = z3.Select(s1.inputs.mem[r], iv), z3.Select(o1.post[r], iv)
                pre2, post2 = z3.Select(s2.inputs.mem[r], iv), z3.Select(o2.post[r], iv)
                changed = z3.Or(in1, in2) if strict else \
                    z3.Or(z3.And(in1, post1 != pre1), z3.And(in2, post2 != pre2))
                c = z3.Implies(changed, z3.And(in1, in2, post1 == post2))
                cs.append(c if N is not None else z3.ForAll([iv], c))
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
        out.append(_memo(cx, "D", ep, [ep], lambda ep=ep, obs=obs, m=m: _d_entry(cx, ep, obs, m),
                         extra=[repr(cx.project.saved.get(ep))]))
        # (internal) every callee's beta must keep what the rest of the entry point observes
        for callee, k in _call_sites(cx, ep):
            mf = cx.contracts.get(callee)
            if mf is None:
                continue
            check = _cut_check_effects if _has_effects(cx.prog[callee]) else _cut_check
            out.append(_memo(cx, "D", f"{callee}@{ep}#{k}", [callee, ep] + _reached(cx, ep),
                             lambda callee=callee, k=k, mf=mf, ep=ep, obs=obs, m=m, check=check:
                             check(cx, ep, obs, callee, k, mf, m)))
    for ep, client in cx.project.clients.items():
        # a client is outside code: no contract of its own, only its domain and observations
        try:
            m = client.adapter()
        except Exception as e:   # noqa: BLE001 (a malformed requires text)
            out.append(Finding("D", ep, False, "client requires parses", str(e)))
            continue
        for callee, k in _call_sites(cx, ep):
            mf = cx.contracts.get(callee)
            if mf is None:
                continue
            check = _cut_check_effects if _has_effects(cx.prog[callee]) else _cut_check
            out.append(_memo(cx, "D", f"{callee}@{ep}#{k}", [callee] + _reached(cx, ep),
                             lambda callee=callee, k=k, mf=mf, ep=ep, obs=client.observations, m=m, check=check:
                             check(cx, ep, obs, callee, k, mf, m), extra=[client.requires, client.observations]))
    from . import adequacy
    out += adequacy.check_decoders(cx)
    return out


def _reached(cx, ep) -> list:
    """Functions with contracts that `ep` calls (transitively): a D-cut proved by propagation
    (M6) depends on their summaries, so its memo key does too."""
    from .summaries import _called
    return sorted(c for c in _called(cx.prog, ep, set()) if c in cx.state.functions)


def _has_effects(fn) -> bool:
    """Can a call to `fn` touch memory, or return a value pointing to memory? (Then a D-cut
    replaces its whole transition, not only its result.)"""
    return any(isinstance(t, CPtr) or has_pointer_fields(t) for _, t in fn.params) or \
        isinstance(fn.ret, CPtr) or has_pointer_fields(fn.ret)


def _d_entry(cx: Context, ep: str, obs: list, m) -> Finding:
    if True:
        # (entry) the entry point's own mapping must not merge observably different outcomes
        s1 = Side(cx, ep, "e1.")
        s2 = Side(cx, ep, "e2.", args=_shared_callbacks(cx, s1, ep))
        D1, D2 = s1.domain(m), s2.domain(m)
        from . import adequacy
        saved = adequacy.saved_terms(cx, ep)     # None: the default saved state (_obs_eq)
        strict = m if saved is not None else None
        same_s = adequacy.saved_eq(saved, s1.ev(), s2.ev(), cx.N) if saved else z3.BoolVal(True)
        cex = None
        for p1 in [p for p in s1.paths(D1, _run_entry(cx, s1)) if p.outcome.kind == "ret"]:
            for p2 in [p for p in s2.paths(D2, _run_entry(cx, s2)) if p.outcome.kind == "ret"]:
                b1, b2 = s1.beta(m, p1.outcome), s2.beta(m, p2.outcome)
                o1, o2 = _observations(cx, s1, p1.outcome, obs), _observations(cx, s2, p2.outcome, obs)
                mdl = _solve_cex(cx, [s1, s2], D1, D2, p1.cond, p2.cond, _eqs(b1, b2, cx.N), same_s,
                                 z3.Not(_obs_eq(cx, s1, p1.outcome, s2, p2.outcome, obs, strict=strict)))
                if mdl is not None:
                    cex = {"x1": s1.describe(mdl), "x2": s2.describe(mdl), "beta (equal)": _show(b1, mdl),
                           "observations x1": _show(o1, mdl), "observations x2": _show(o2, mdl)}
                    wit = replay.Witness(mdl, [(ep, s1.inputs), (ep, s2.inputs)], lambda n1, n2: z3.And(
                        _eqs(s1.beta(m, n1), s2.beta(m, n2), cx.N), same_s,
                        z3.Not(_obs_eq(cx, s1, n1, s2, n2, obs, strict=strict))))
                    break
            if cex:
                break
        ob = f"beta_{ep} keeps every observation of {ep} ({', '.join(obs)})"
        f = Finding("D", ep, cex is None, ob, "" if cex is None else
                    f"beta_{ep} merges outcomes that the outside world can tell apart", cex,
                    [] if cex is None else [ep], exhaustive=cex is None and cx.exhaustive(ep),
                    witness=wit if cex is not None else None)
        if f.ok and not f.exhaustive:
            def post(in1, o1, in2, o2):
                sh1, sh2 = _InputsSide(in1), _InputsSide(in2)
                same = adequacy.saved_eq(saved, TermEval(in1, None), TermEval(in2, None), None) if saved \
                    else z3.BoolVal(True)
                return z3.Implies(z3.And(_eqs(_beta_u(cx, m, in1, o1), _beta_u(cx, m, in2, o2), None), same),
                                  _obs_eq(cx, sh1, o1, sh2, o2, obs, N=None, strict=strict))
            _try_prove(cx, f, ep, lambda e1, e2: z3.BoolVal(True), post, m)
        if f.ok and not f.exhaustive:
            _d_by_summaries(cx, f, ep, m, obs, saved)
        if strict or any(o != "ret" for o in obs):
            f.detail = (f.detail + " " if f.detail else "") + f"[{adequacy.saved_note(cx, ep)}]"
        return f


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
    all1 = side.paths(z3.And(D, Dalt), _run_entry(cx, side, cut=(callee, k)))
    runs1 = [p for p in all1 if p.outcome.kind == "ret"]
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
            mdl = _solve_cex(cx, [side, alt], D, Dalt, p1.cond, p2.cond, val_eq(b1, b2, cx.N),
                             z3.Not(_obs_eq(cx, side, p1.outcome, side, p2.outcome, obs)))
            if mdl is not None:
                cex = {f"{ep} inputs": side.describe(mdl),
                       f"{callee} result v1 (actual)": _show([v1], mdl),
                       f"{callee} result v2 (from {callee}{tuple(_show([a], mdl) for a in args2)})": _show([v2], mdl),
                       f"beta_{callee}(v1) = beta_{callee}(v2)": _show([b1], mdl),
                       f"observations with v1": _show(o1, mdl), f"observations with v2": _show(o2, mdl)}
                def claim(n1, n2):   # both runs natively, the second with call #k on alt's arguments
                    (a1, r1), (a2, r2) = replay.captured(cx.prog[callee], n1), replay.captured(cx.prog[callee], n2)
                    return z3.And(val_eq(_beta_at(cx, callee, mf, a1, r1), _beta_at(cx, callee, mf, a2, r2), cx.N),
                                  z3.Not(_obs_eq(cx, side, n1, side, n2, obs)))
                return Finding("D", f"{callee}@{ep}", False, ob,
                               f"beta_{callee} erases information that {ep} later makes observable", cex, [callee],
                               witness=replay.Witness(mdl, [(ep, side.inputs), (ep, side.inputs)], claim,
                                                      cuts=[(callee, k, None), (callee, k, alt_args)]))
    return _cut_proved(cx, _cut_pass(cx, ep, callee, k, ob, all1), ep, obs, callee, k, m_ep)


_CUT_NOTE = ("not replayed: the second run is hybrid (one call's memory effect replaced by another the callee "
             "could make), which the compiled C cannot execute")


def _cut_pass(cx, ep, callee, k, ob, paths) -> Finding:
    """A D-cut that found no counterexample. If no defined run reaches the call site, the cut
    compared nothing: when exploration was complete (no path cut by the bound) the call is dead
    under `requires` and the obligation holds; otherwise it is unchecked, not evidence."""
    if not any(p.outcome.kind == "ret" and p.outcome.captured is not None for p in paths):
        if any(p.outcome.kind == "bound" for p in paths):
            return Finding("D", f"{callee}@{ep}", True, ob,
                           f"call #{k + 1} of {callee} is not reached by any execution of {ep} within the bound "
                           f"(N={cx.N}): nothing was compared", vacuous_bound=True)
        return Finding("D", f"{callee}@{ep}", True, ob,
                       f"call #{k + 1} of {callee} is unreachable under requires_{ep}", exhaustive=True)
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
    all1 = side.paths(D, _run_entry(cx, side, cut=(callee, k), effects=True))
    runs1 = [p for p in all1 if p.outcome.kind == "ret"]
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
            mdl = _solve_cex(cx, [side], D, p1.cond, p2.cond, d1, d2, _eqs(b1, b2, cx.N),
                             z3.Not(_obs_eq(cx, side, p1.outcome, side, p2.outcome, obs)))
            if mdl is not None:
                cex = {f"{ep} inputs": side.describe(mdl),
                       f"beta_{callee} (equal)": _show(b1, mdl),
                       f"observations with {callee}'s actual effect": _show(o1, mdl),
                       f"observations with another effect of {callee}": _show(o2, mdl)}
                return Finding("D", f"{callee}@{ep}", False, ob,
                               f"beta_{callee} drops an effect of {callee} (its result or a write through a "
                               f"pointer) that {ep} later makes observable", cex, [callee],
                               witness=replay.Witness(mdl, [(ep, side.inputs)], note=_CUT_NOTE))
    return _cut_proved(cx, _cut_pass(cx, ep, callee, k, ob, all1), ep, obs, callee, k, m_ep)


def _cut_proved(cx, f: Finding, ep, obs, callee, k, m_ep) -> Finding:
    """A bounded D-cut pass, upgraded to all sizes by backward propagation when possible (M6)."""
    from . import adequacy
    adequacy.prove_cut(cx, f, ep, obs, callee, k, m_ep)
    return f


def _beta_at(cx, fname, m, args, ret):
    fn = cx.prog[fname]
    base = make_c_inputs(fn, cx.N, "cut.")
    inputs = CInputs(fn, {n: a for (n, _), a in zip(fn.params, args)}, base.mem, base.regions, base.bounds, "cut.")
    return TermEval(inputs, cx.N, post_mem=base.mem, ret=ret).ev(m.gamma_ret, None)


# --------------------------------------------------------------- driver


def check_e(cx: Context) -> list[Finding]:
    """Constraint 2: conversions on flow sites (eq. 2, construction, fan-in), `conversions.py`."""
    from .conversions import check_e as run
    return run(cx)


CHECKS = {"A": check_a, "B": check_b, "C": check_c, "D": check_d, "E": check_e}


def run_checks(project: Project, state: MigrationState, which: str = "ABCDE") -> list[Finding]:
    """Run the selected checks, record counterexamples, and update mapping statuses.
    The C semantics come from the project's back end: the cfront interpreter + z3 (default) or
    CBMC (`"backend": "cbmc"`, semadapt/cbmc/checks_cbmc.py)."""
    if getattr(project, "backend", "z3") == "cbmc":
        from .cbmc.checks_cbmc import run_checks_cbmc
        return run_checks_cbmc(project, state, which)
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
    replay.confirm_all(cx, findings)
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
                {"detail": f.detail}, list(f.affected), "open", state.round, f.confirmed, f.replay,
                replay.witness_inputs(f.witness) if f.confirmed and f.witness is not None else []))
    involved = {}
    for f in findings:
        for name in _subjects(f, state):
            involved.setdefault(name, []).append(f)
    for name, fs in state.functions.items():
        if fs.frozen:
            continue
        if name in failed:
            fs.mapping_status = "vacuous" if all(f.vacuous for f in failed[name]) else "falsified"
            fs.status_reason = "; ".join(f"check {f.check}: {f.detail or f.obligation}" for f in failed[name])
        elif fs.contract is not None:
            mine = involved.get(name, [])
            timeouts = [f for f in mine if f.timed_out or f.unsupported or f.vacuous_bound]
            certified = mine and all(f.exhaustive for f in mine)
            if timeouts:
                fs.mapping_status = "inconclusive"
                why = lambda f: ("unsupported C" if f.unsupported else
                                 "no execution within the bound" if f.vacuous_bound else "timed out")
                fs.status_reason = "no counterexample, but undecided: " + "; ".join(
                    f"check {f.check} {f.subject} {why(f)}" for f in timeouts)
            else:
                fs.mapping_status = "certified" if certified else "validated"
                fs.status_reason = ("all checks exhaustive (loop-free, no array inputs)" if certified else
                                    "survived bounded falsification")


def _subjects(f: Finding, state) -> list[str]:
    if f.check == "E":
        return []      # conversions are edge state: they never change a mapping status (failures use `affected`)
    subj = f.subject
    if "->" in subj:
        prod, rest = subj.split("->", 1)
        return [prod, rest.split(".", 1)[0]]
    if "@" in subj:
        return [subj.split("@")[0]]
    return [subj] if subj in state.functions else []


# ------------------------------------------------------------ assumption report


ASSUMPTION_TIMEOUT_S = 10.0    # budget per (clause, check) re-run


def assumption_report(project: Project, state: MigrationState, name: str) -> list[dict]:
    """Which `requires` clauses of `name` are load-bearing (the note's Step 7: report the
    verdict together with its assumptions).

    For each clause d_i of D = d_1 ∧ ... ∧ d_k, re-run the function's own checks (A, B, and D
    at an entry point) under D \\ {d_i}:
      needed     some check fails: the counterexample is an input that only d_i excludes;
      proof      nothing fails within the bound, but the unbounded summary proof (summaries.py)
                 that succeeds with D fails without d_i (e.g. an overflow bound n <= 1000000:
                 its counterexamples are longer than N);
      unused     nothing fails (bounded, or proved): d_i is not needed by these checks;
      undecided  a re-run timed out.
    Followed by the checker's own modelling assumptions for this function, and the project's
    stated environment assumptions (`assumptions` in migration.json)."""
    from .syntax import print_term
    cx = Context(project, state)
    m = cx.contracts.get(name)
    out = []
    summary = None
    if m is not None and not _loop_free(cx.prog[name]):
        summary = _summary(cx, name)
    if m is not None:
        clauses = list(_conjuncts(m.domain))
        for i, c in enumerate(clauses):
            weaker = dsl.Adapter(domain=clauses[:i] + clauses[i + 1:], alpha=m.alpha, gamma_ret=m.gamma_ret,
                                 gamma_post=m.gamma_post, obligations=m.obligations)
            out.append({"clause": print_term(c), **_without_clause(cx, name, weaker, summary)})
        cx.contracts[name] = m
    out += [{"clause": a, "status": "model"} for a in model_assumptions(project, name, summary)]
    out += [{"clause": a, "status": "stated"} for a in project.assumptions]
    if name in state.functions:
        state.functions[name].assumptions = out
    return out


def _without_clause(cx: Context, name: str, weaker, summary=None) -> dict:
    global CHECK_TIMEOUT_S
    cx.contracts[name] = weaker
    reruns = [("A", lambda: _a_semantic(cx, name)), ("B", lambda: _b_one(cx, name, weaker))]
    if name in cx.project.entry_points:
        obs = cx.project.observations.get(name, ["ret"])
        reruns.append(("D", lambda: _d_entry(cx, name, obs, weaker)))
    saved, CHECK_TIMEOUT_S = CHECK_TIMEOUT_S, ASSUMPTION_TIMEOUT_S
    undecided = []
    try:
        for check, run in reruns:
            f = _timed(check, name, [name], run)
            if not f.ok:
                return {"status": "needed", "by": check, "detail": f.detail or f.obligation,
                        "counterexample": f.counterexample or {}}
            if f.timed_out or f.unsupported:
                undecided.append(check)
    finally:
        CHECK_TIMEOUT_S = saved
    if undecided:
        return {"status": "undecided", "by": ",".join(undecided)}
    if summary is not None and summary.proved:
        r = _summary(cx, name)
        if r.reason.startswith("not finished"):
            return {"status": "undecided", "by": "summary"}
        if not r.proved:
            return {"status": "proof", "by": "summary",
                    "detail": f"no counterexample within N={cx.N}, but without it {r.reason or 'the proof fails'}"}
    return {"status": "unused", "detail": f"no check of {name} fails without it (bounded, N={cx.N})"}


def model_assumptions(project: Project, name: str, summary=None) -> list[str]:
    """What the checker itself assumes about `name` (properties of the C model, not of D).
    `summary` (a SummaryResult) tells whether termination is proved (ranking functions) or assumed."""
    from .types import CFunPtr
    fn = project.program[name]
    ptrs = [p for p, t in fn.params if isinstance(t, CPtr) and not isinstance(t, CFunPtr)]
    out = []
    if len(ptrs) > 1:
        out.append(f"pointer parameters {', '.join(ptrs)} address disjoint memory regions")
    if any(isinstance(t, CFunPtr) for _, t in fn.params) and not fn.stateful_callbacks:
        out.append("callbacks are pure functions of their arguments (no effect on memory or context)")
    elif any(isinstance(t, CFunPtr) for _, t in fn.params):
        out.append("callbacks write only their context: f(x, ctx) returns G(x, c) and sets the context's "
                   "state c to H(x, c), G and H arbitrary; the callback does not touch any other memory")
    if _allocates(project, name):
        out.append("allocation succeeds: malloc / calloc never return NULL")
    if name in project.entry_points:
        from .adequacy import DEFAULT_SAVED
        saved = project.saved.get(name)
        if saved is None and any(o != "ret" for o in project.observations.get(name, ["ret"])):
            out.append(f"check D at {name}: {DEFAULT_SAVED}")
        elif saved is not None:
            out.append(f"check D at {name}: saved caller state s(x) = {saved or 'none'} (observations compared exactly)")
    if not _loop_free(fn):
        if summary is not None and summary.terminates:
            term = f"terminates (proved: ranking {', '.join(summary.ranking)})"
        else:
            why = summary.ranking if summary is not None else []
            term = "terminates (assumed" + (f": {'; '.join(why)}" if why else "") + ")"
        out.append(f"{term}; executions with more than {project.N + 2} loop iterations or arrays longer "
                   f"than {project.N} are checked only by an unbounded proof, if one is found")
    return out


def _allocates(project: Project, name: str) -> bool:
    """Does `name` (or a function it calls) call malloc or calloc?"""
    from .summaries import _called

    class V(c_ast.NodeVisitor):
        found = False

        def visit_FuncCall(self, n):
            if isinstance(n.name, c_ast.ID) and n.name.name in ("malloc", "calloc"):
                self.found = True
            self.generic_visit(n)
    for f in {name} | _called(project.program, name, set()):
        if f in project.program.functions and f not in ("malloc", "calloc"):
            v = V()
            v.visit(project.program[f].body)
            if v.found:
                return True
    return False


def format_assumptions(rows: list[dict]) -> str:
    lines = []
    for r in rows:
        s = r["status"]
        tail = {"needed": f"needed by check {r.get('by')}: {r.get('detail', '')}",
                "unused": "unused (no check fails without it, bounded)",
                "undecided": f"undecided (check {r.get('by')} timed out without it)",
                "proof": f"needed by the unbounded proof: {r.get('detail', '')}",
                "model": "checker assumption", "stated": "stated in migration.json"}[s]
        clause = r["clause"] if len(r["clause"]) <= 40 else r["clause"] + "\n" + " " * 42
        lines.append(f"  {clause:<40} {tail}")
        for k, v in (r.get("counterexample") or {}).items():
            lines.append(f"      {k}: {v}")
    return "\n".join(lines)

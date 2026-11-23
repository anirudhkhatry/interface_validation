"""Constraint 3 (observational adequacy) by backward propagation; explicit saved state; final
decoders (plan M6, the note's Step 5).

**Backward propagation (D-cuts for all sizes).** A D-cut at call site k of f inside an entry point
or client K (`checks._cut_check*`) is the obligation, for every input x of K,

    D_K(x) ∧ t₁ = f's actual transition at the call ∧ t₂ another transition f can make
        ∧ β_f(t₁) = β_f(t₂)   ⇒   Obs_K(K[t₁]) = Obs_K(K[t₂])

where K[t] is K with the call's transition replaced by t (its result, and the memory it leaves).
The bounded check re-runs the continuation (the rest of K) for inputs of size ≤ N. Here the
continuation is *not* re-run: its observation is propagated backward to a requirement on t,

    Req(t₁, t₂) := Obs_K(K[t₁]) = Obs_K(K[t₂])   computed as the weakest precondition of
                   "Obs₁ = Obs₂" through the continuation:
      x := e                   wp = R[e/x]
      if c then S₁ else S₂     wp = (c ⇒ wp(S₁, R)) ∧ (¬c ⇒ wp(S₂, R))
      r := g(a), g loop-free   wp of g's body (inlined)
      r := g(a), g with loops  wp = D_g(a) ∧ ∀r, M'. Obl_g(a, M, r, M') ⇒ R[r, M'/r, M]
                               (g's proved summary: Obl_g holds on every terminating run in D_g)

and the obligation becomes `D_K ∧ Spec_f(t₁) ∧ Spec_f(t₂) ∧ β_f(t₁) = β_f(t₂) ⇒ Req(t₁, t₂)`, one
quantifier-free query per pair of continuation paths, with spec lemma instances (`spec.instances`)
for Sum / Strip / Count. The wp is computed by symbolic execution forward (equivalent for a
loop-free continuation): every path ends in an outcome whose observation is a term over the
transition t and the fresh results of summarized calls, constrained by their obligations.

For the note's client `b = make_bytes(src, n); s = sum_bytes(b); l = stored_length(b)` with the
summaries `Return = Sum(b) as u32` and `Return = b.len`, the requirement on b's representation is
`Sum(v₁) mod 2³² = Sum(v₂) mod 2³² ∧ |v₁| = |v₂|`, which the identity `Vec<u8>` meets and `strip`
does not.

What a transition t of f is (sound over-approximations of the bounded check's transitions):

* the call's arguments y: copy 1 the actual ones; copy 2 the caller's pointers (also inside
  structs) with the alternative's scalars (`checks._keep_pointers`);
* the pre-state P: copy 1 the caller's memory; copy 2 the caller's memory with every cell
  reachable from the arguments fresh;
* f with loops: f's proved summary — D_f(y, P) (proved at copy 1's call, assumed for copy 2:
  that is what "a transition f can make" means), the result and every reachable cell fresh, the
  obligations Obl_f assumed, and the validity of β_f's reads (part of the proved summary);
  a struct result with pointer fields gets fresh blocks of its own, allowed only after checking
  (on the summary's cut paths, i.e. for all sizes) that f returns only blocks it allocated itself;
  f loop-free: f's body;
* after the call (copy 2), the bounded check keeps the alternative's writes and the caller's
  values elsewhere; the written set is unknown here, so every reachable cell holds either
  (`If(w[i], post[i], actual[i])`, w arbitrary).

Paths: a path that ends in undefined behaviour, or where a summarized callee's precondition
may fail, must be infeasible (proved), so no execution is dropped. Calls before the cut use the
same fresh symbols in both copies (they are the same deterministic execution of the prefix);
calls after it use symbols of their own per copy.

**Saved state s(x).** Check D at an entry point compares two inputs x₁, x₂ with equal target
results. What the caller still knows about its own state matters (the note: δ may use saved
caller state s(x)). Three declarations (`saved` in migration.json, per entry point):

    default (absent)   s(x) = the caller's copy of its observed memory, used only where the call
                       does not write:  ∀ observed cell i.
                         (post₁[i] ≠ pre₁[i] ∨ post₂[i] ≠ pre₂[i]) ⇒ post₁[i] = post₂[i]
                       ⇔ there is δ(b, s) = s ⊕ W(b) with W(b) a partial write map decoded from
                         the Rust result b alone (see M6.md for the proof)
    {} (empty)         no saved state: Obs compared exactly, post₁ = post₂ on every observed cell
    {name: term, ...}  s(x) = (term₁(x), ...), C terms over the pre-state; the obligation is
                       β₁ = β₂ ∧ s(x₁) = s(x₂) ⇒ Obs₁ = Obs₂ (exact)

At a D-cut both runs share the entry's input x, so any saved state is equal in both and the
default rule coincides with exact comparison: saved state only matters at the entry.

**Final decoder δ.** `decoders` in migration.json, per point (an entry point E, or a cut point
`f@K` whose β_f value is decoded): one DSL term per observation (`ret`, `ret.field`, or an
observed pointer parameter), over `r` (β_ret at the point), the names of β_post values, and the
saved names of the entry. Obligation: `D(x) ⇒ δ(β_out(C(x)), s(x)) = Obs(C(x))` (integers
compared as mathematical integers). Syntactic guard: δ may not read source state (no Pre, Post,
Return, memory access, closures, C parameters): the source is not re-run. A decoder passing does
not establish internal adequacy (that is the D-cuts' job), and the finding says so.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import z3

from . import deadline, dsl, spec
from .cfront import NULLS, CInputs, CInterp, CUnsupported, PointerInputs, UBSignal, pointer_values, sym_struct
from .engine import Outcome, explore
from .semantics import TermEval
from .types import CInt, CStruct, CVoid
from .values import BoolV, IntV, OpaqueV, OptV, ResV, SeqV, StructV, TupleV, UnitV, u64, val_eq

SOLVER_TIMEOUT_MS = 20000
PRECONDITION = "propagation: the precondition of "

DEFAULT_SAVED = ("default saved state s(x): the caller's own copy of its observed memory, used only where "
                 "the call does not write (memory the call leaves unchanged is not information the target "
                 "result has to carry)")


# ------------------------------------------------------------------ saved state


def saved_terms(cx, ep: str):
    """None (the default rule), or [(name, term)] declared for entry point `ep` (possibly empty)."""
    from .syntax import parse_term
    decl = getattr(cx.project, "saved", {}).get(ep)
    if decl is None:
        return None
    if isinstance(decl, list):
        decl = {f"s{i}": t for i, t in enumerate(decl)}
    out = []
    for name, text in decl.items():
        t = parse_term(text, cx.structs) if isinstance(text, str) else text
        bad = [type(s).__name__ for s in dsl.subterms(t) if isinstance(s, (dsl.Return, dsl.Post))]
        if bad:
            raise ValueError(f"saved state {name} = {dsl.pretty(t)} must be a pre-state term (uses {bad[0]})")
        out.append((name, t))
    return out


def extent(m, inputs, param: str):
    """n for `ValidRegion(param, n)` in m's requires, in the pre-state of `inputs` (the observed
    extent of *param when observations are compared exactly), else None."""
    from .checks import _conjuncts
    for d in _conjuncts(m.domain):
        if isinstance(d, dsl.ValidRegion) and d.p == dsl.Var(param):
            ev = TermEval(inputs, None)
            return ev.as_u64(ev.ev(d.n, "pre"))
    return None


def saved_values(terms, ev: TermEval) -> list:
    return [ev.ev(t, "pre") for _, t in terms]


def saved_note(cx, ep: str) -> str:
    terms = saved_terms(cx, ep)
    if terms is None:
        return DEFAULT_SAVED
    if not terms:
        return "no saved state: observations compared exactly"
    return "saved state s(x) = (" + ", ".join(f"{n} = {dsl.pretty(t)}" for n, t in terms) + \
        "), observations compared exactly"


def saved_eq(terms, ev1: TermEval, ev2: TermEval, N):
    if not terms:
        return z3.BoolVal(True)
    return z3.And([val_eq(a, b, N) for a, b in zip(saved_values(terms, ev1), saved_values(terms, ev2))])


# --------------------------------------------------------- propagation interpreter


def _loops_in(prog, name) -> bool:
    from .product import _loops
    return bool(_loops(prog[name].body))


@dataclass
class _Plan:
    cx: object
    cut: tuple | None              # (callee, occurrence) or None (no cut: the actual run)
    copy: int                      # 1: actual transition at the cut; 2: another transition
    summarized: dict               # callee -> (contract, beta reads valid by the proved summary)
    used: list = field(default_factory=list)


class _PropInterp(CInterp):
    """Runs an entry point / client with every looping callee replaced by its proved summary and
    the cut call replaced by a transition of the callee (see the module docstring)."""

    def __init__(self, prog, ctx, mem, regions, plan: _Plan):
        super().__init__(prog, ctx, mem, regions)
        self.plan = plan
        self.seen: dict = {}
        self.after = False
        self.n = 0
        self.captured = None       # beta_f values at the cut

    def call(self, name, args):
        if self.depth >= 1 and name in self.prog.functions:
            cut = self.plan.cut
            if cut is not None and self.depth == 1 and name == cut[0]:
                i = self.seen.get(name, 0)
                self.seen[name] = i + 1
                if i == cut[1]:
                    return self._transition(name, args, cut=True)
            if name in self.plan.summarized:
                return self._transition(name, args, cut=False)
        return super().call(name, args)

    def _assume(self, c):
        """Add a fact that holds on every real execution reaching this point (no fork: the
        negation has no real executions). An inconsistent path makes the final queries
        vacuous, which is sound for it; `prove_cut` checks that some path is consistent."""
        self.ctx.pc.append(c)

    def _reachable_keys(self, args):
        bases = {p.region for a in args for _, p in pointer_values("", a) if p.region is not None} | \
            {a.region for a in args if isinstance(a, OpaqueV) and a.region is not None}
        bases |= {t for b in bases for t in self.field_targets(b)}
        keys = [k for k in self.mem if any(k == b or k.startswith(b + ".") or k.startswith(b + "->")
                                           for b in bases)]
        if any(k.endswith(NULLS) or k + NULLS in self.mem for k in keys):
            raise CUnsupported("propagation: a call that can reach pointer cells in memory (it could re-point them)")
        return [k for k in keys if k not in self.readonly]

    def _transition(self, name, args, cut: bool):
        from . import checks, product
        fn = self.prog[name]
        plan = self.plan
        alt = cut and plan.copy == 2
        if cut:
            tag = f"cut{plan.copy}."
        elif not self.after:
            tag = f"pre{self.n}."          # the prefix: the same execution in both copies
        else:
            tag = f"k{plan.copy}.{self.n}."
        self.n += 1
        actual = [self.coerce(a, t) for (_, t), a in zip(fn.params, args)]
        A = dict(self.mem)
        keys = self._reachable_keys(actual)
        if alt:
            altin = product.unbounded_inputs(fn, tag + "alt.")
            y = [checks._keep_pointers(a, altin.args[p]) for (p, _), a in zip(fn.params, actual)]
            P = dict(A)
            for k in keys:
                P[k] = z3.Const(f"{tag}pre!{k}", A[k].sort())
        else:
            y, P = actual, A
        m = plan.cx.contracts.get(name)
        inputs = CInputs(fn, {p: v for (p, _), v in zip(fn.params, y)}, P, self.regions, [], tag)
        summary = plan.summarized.get(name)
        if summary is None and cut and _loops_in(self.prog, name):
            raise CUnsupported(f"propagation: {name} has a loop and no proved summary")
        if summary is not None or alt:
            if m is None:
                raise CUnsupported(f"propagation: {name} has no contract")
            D = z3.And([TermEval(inputs, None).pred(d, "pre") for d in m.domain] or [z3.BoolVal(True)])
            if alt:
                self._assume(D)                 # another transition: from f's domain only
            elif not self.ctx.branch(D):
                self.ub(PRECONDITION + name)    # must be shown unreachable
        if summary is None:                     # loop-free: f's own body
            self.mem = dict(P)
            ret = super().call(name, y)
            post = dict(self.mem)
            plan.used.append((name, "inlined (loop-free)", self.after))
        else:
            m, reads_valid = summary
            post = dict(P)
            for k in keys:
                post[k] = z3.Const(f"{tag}post!{k}", P[k].sort())
            ret = self._fresh_result(fn, tag, post)
            gev = TermEval(inputs, None, pre_mem=P, post_mem=post, ret=ret, regions=self.regions)
            self._assume(z3.And([gev.pred(o, None) for o in m.obligations] or [z3.BoolVal(True)]))  # the summary
            if reads_valid:
                gev.ev(m.gamma_ret, None)
                for t in m.gamma_post.values():
                    gev.ev(t, None)
                if gev.side:
                    self._assume(z3.And([c for c, _ in gev.side]))   # beta's reads are valid (proved summary)
            plan.used.append((name, "summary: " + "; ".join(dsl.pretty(o) for o in m.obligations), self.after))
        if cut:
            bev = TermEval(inputs, None, pre_mem=P, post_mem=post, ret=ret, regions=self.regions)
            self.captured = [bev.ev(m.gamma_ret, None)] + [bev.ev(t, None) for t in m.gamma_post.values()]
            self.after = True
        if alt:     # the alternative's writes where it wrote (unknown: w), the caller's values elsewhere
            i = z3.BitVec("prop!i", 64)
            for k in keys:
                w = z3.Array(f"{tag}wrote!{k}", A[k].sort().domain(), z3.BoolSort())
                post[k] = z3.Lambda([i], z3.If(w[i], post[k][i], A[k][i]))
        self.mem = post
        return ret

    def _fresh_result(self, fn, tag, post):
        t = fn.ret
        if isinstance(t, CInt):
            return IntV(z3.BitVec(f"{tag}ret", t.bits), t.bits, t.signed)
        if isinstance(t, CVoid):
            return UnitV()
        if isinstance(t, CStruct):
            from .cfront import has_pointer_fields
            if has_pointer_fields(t):
                why = fresh_blocks_only(self.plan.cx, fn.name)
                if why:
                    raise CUnsupported(f"propagation: {fn.name}'s result: {why}")
            mem, regions = {}, {}
            v = sym_struct(t, f"{tag}ret", PointerInputs(mem, regions, [], None, tag), f"{tag}ret")
            post.update(mem)
            self.regions.update(regions)
            return v
        raise CUnsupported(f"propagation: return type {t}")


def fresh_blocks_only(cx, name: str) -> str:
    """'' if every pointer field of `name`'s result points, on every path of the summary's
    exploration (all input sizes), to the start of a distinct block the call allocated itself
    (or is NULL); otherwise the reason. Then a result with fresh blocks of its own is exact."""
    from . import checks, summaries
    cache = cx.project.__dict__.setdefault("_fresh_blocks", {})
    if name in cache:
        return cache[name]
    m = cx.contracts[name]
    why = ""
    try:
        fn = cx.prog[name]
        inputs = summaries.product_inputs(fn)
        D = z3.And([TermEval(inputs, None).pred(d, "pre") for d in m.domain] or [z3.BoolVal(True)])
        callees = {c: checks._proved_contract(cx, c) for c in summaries._called(cx.prog, name, set())
                   if _loops_in(cx.prog, c)}
        if any(v is None for v in callees.values()):
            why = "a callee with a loop has no proved summary"
        else:
            ps = summaries._explore(cx.prog, inputs, name, D, cx.loop_cap, callees)
            for _cuts, _pc, o in ps.ret:
                regions = []
                for path, p in pointer_values("ret", o.value):
                    if p.region is None:
                        continue
                    if p.region in inputs.regions or not p.region.startswith("heap#"):
                        why = f"{path} may point to memory the call did not allocate ({p.region})"
                    elif not z3.is_true(z3.simplify(p.off == 0)):
                        why = f"{path} may point inside a block"
                    elif p.region in regions:
                        why = f"two pointer fields share block {p.region}"
                    regions.append(p.region)
    except Exception as e:      # noqa: BLE001
        why = f"not established ({type(e).__name__})"
    cache[name] = why
    return why


def _summarized(cx, ep: str, extra=()):
    """callee -> (contract, beta reads valid) for every looping function reachable from `ep`; None
    and the reason when one lacks a proved summary."""
    from . import checks, summaries
    out = {}
    for c in summaries._called(cx.prog, ep, set()) | set(extra):
        if c not in cx.prog.functions or not _loops_in(cx.prog, c):
            continue
        m = checks._proved_contract(cx, c)
        if m is None:
            return None, f"{c} has a loop and no proved summary"
        out[c] = (m, True)
    return out, ""


def _propagation_runs(cx, ep, m_ep, cut, copies, inputs, summarized):
    """{copy: [(pc, Outcome)]} of `ep` under the plan, and the summaries used; raises
    _NotProved when a path is cut by the bound or may be undefined."""
    D = z3.And([TermEval(inputs, None).pred(d, "pre") for d in m_ep.domain] or [z3.BoolVal(True)])
    runs, used = {}, []
    for copy in copies:
        plan = _Plan(cx, cut, copy, summarized)

        def run(ctx, plan=plan):
            it = _PropInterp(cx.prog, ctx, inputs.mem, inputs.regions, plan)
            try:
                v = it.call(ep, [inputs.args[n] for n, _ in cx.prog[ep].params])
                out = Outcome("ret", v, post=it.mem)
            except UBSignal as e:
                out = Outcome("ub", post=it.mem, msg=str(e))
            out.captured = it.captured
            out.regions = it.regions
            return out
        paths = explore(run, [D], loop_cap=cx.loop_cap, merge=False)
        rets = []
        for p in paths:
            o = p.outcome
            if o.kind == "bound":
                raise _NotProved("a loop of the continuation is not summarized")
            if o.kind == "ub":
                if not _unsat([D] + list(p.pc)):
                    raise _NotProved(f"a path may be undefined or leave a callee's domain ({o.msg})")
                continue
            rets.append((p.pc, o))
        runs[copy] = rets
        for u in plan.used:
            if u not in used:
                used.append(u)
    return D, runs, used


class _NotProved(Exception):
    pass


def _short(v, n: int = 160) -> str:
    s = str(v)
    return s if len(s) <= n else s[:n] + "..."


def _unsat(fs) -> bool:
    return _model(fs) is None


def _model(fs):
    """None if fs is unsatisfiable (with the spec lemma instances), else a model."""
    deadline.check()
    s = z3.Solver()
    s.set("timeout", deadline.ms_left(SOLVER_TIMEOUT_MS))
    s.add(*fs, *spec.instances(fs))
    r = s.check()
    if r == z3.unknown:
        raise _NotProved("a solver query was undecided")
    return s.model() if r == z3.sat else None


def _functional(m):
    """e for an obligation `Return == e` (or `e == Return`) of contract m, else None."""
    for o in (m.obligations if m is not None else []):
        if isinstance(o, dsl.Cmp) and o.op == "==":
            if o.a == dsl.Return() and dsl.Return() not in dsl.subterms(o.b):
                return o.b
            if o.b == dsl.Return() and dsl.Return() not in dsl.subterms(o.a):
                return o.a
    return None


def requirement_text(cx, ep, callee, used) -> str:
    """The requirement on beta_callee's value v, read off the continuation (for the report): for
    each later call g that receives v (data-flow edges of ep), the value g's summary makes
    observable, `e_g[p := v]` for an obligation `Return == e_g`; M(v₁) = M(v₂) must give equal
    e_g. The proof itself uses the whole continuation (`prove_cut`), not this text."""
    later = [(n, h) for n, h, after in used if after]
    how = dict(later)
    parts = []
    for e in cx.project.edges:
        if e.producer != callee or e.caller != ep:
            continue
        eg = _functional(cx.contracts.get(e.consumer))
        what = f"{dsl.pretty(eg)} [{e.param} := v]" if eg is not None else f"the result of {e.consumer}"
        parts.append(f"{what} (via {e.consumer}: {how.get(e.consumer, 'inlined (loop-free)')})")
    if parts:
        return "M(v1) = M(v2) must give equal " + ", ".join(parts)
    rest = "; ".join(f"{n}: {h}" for n, h in later)
    return "v reaches the observations without a later call reading it" + (f" (continuation: {rest})" if rest else "")


def prove_cut(cx, f, ep: str, obs: list, callee: str, k: int, m_ep) -> None:
    """Upgrade a bounded D-cut `f` (callee at call k inside ep) to a proof for all input sizes by
    backward propagation through proved summaries (module docstring). Leaves `f` unchanged, with
    a note in its detail, when a step is not available."""
    from . import checks, product
    if not f.ok or f.exhaustive or f.vacuous_bound:
        return
    try:
        if _loops_in(cx.prog, ep):
            raise _NotProved(f"{ep} has a loop of its own")
        summarized, why = _summarized(cx, ep, [callee])
        if summarized is None:
            raise _NotProved(why)
        inputs = product.unbounded_inputs(cx.prog[ep], "pk.")
        D, runs, used = _propagation_runs(cx, ep, m_ep, (callee, k), (1, 2), inputs, summarized)
        if not any(o.captured is not None and not _unsat([D, *pc]) for pc, o in runs[1]):
            raise _NotProved("no consistent path reaches the call (vacuous)")
        side = checks._InputsSide(inputs)
        for pc1, o1 in runs[1]:
            if o1.captured is None:
                continue
            for pc2, o2 in runs[2]:
                if o2.captured is None:
                    continue
                hyp = checks._eqs(o1.captured, o2.captured, None)
                goal = checks._obs_eq(cx, side, o1, side, o2, obs, N=None)
                mdl = _model([D, *pc1, *pc2, hyp, z3.Not(goal)])
                if mdl is not None:
                    show = lambda o: _short(checks._show(checks._observations(cx, side, o, obs), mdl))
                    raise _NotProved(
                        "the propagated requirement does not follow from equal beta values; summary-level "
                        f"witness (not checked against the C, the bounded search gives real ones): beta_{callee} "
                        f"{_short(checks._show(o1.captured, mdl))}, observations {show(o1)} vs {show(o2)}")
    except _NotProved as e:
        f.detail = (f.detail + " " if f.detail else "") + f"(propagation: {e})"
        return
    except Exception as e:      # noqa: BLE001 (an upgrade attempt never turns a pass into a failure)
        f.detail = (f.detail + " " if f.detail else "") + f"(propagation not finished: {type(e).__name__}: {e})"
        return
    f.exhaustive = f.proved = True
    f.detail = (f"proved for all input sizes by backward propagation of Obs_{ep} ({', '.join(obs)}) through "
                f"the continuation: requirement on beta_{callee}'s value v: " + requirement_text(cx, ep, callee, used))


# ------------------------------------------------------------------ decoders


_DECODER_OK = (dsl.Var, dsl.Const, dsl.Cast, dsl.Arith, dsl.Tuple, dsl.Field, dsl.StructLit, dsl.If, dsl.Cmp,
               dsl.And, dsl.Or, dsl.Not, dsl.Implies, dsl.TrueP, dsl.SomeT, dsl.NoneT, dsl.OkT, dsl.ErrT,
               dsl.SumOf, dsl.CountOf, dsl.Strip, dsl.SetOf, dsl.SortedOf, dsl.IsSome, dsl.Unwrap, dsl.Len)


def decoder_guard(t, allowed: set) -> str:
    """'' if decoder term t reads only the Rust result and the saved state, else the reason
    (δ must not re-run the source: no Pre / Post / Return / memory / closures / C parameters)."""
    for s in dsl.subterms(t):
        if not isinstance(s, _DECODER_OK):
            return f"{dsl.pretty(s)} reads source state ({type(s).__name__})"
        if isinstance(s, dsl.Var) and s.name not in allowed:
            return f"{s.name} is neither the Rust result nor a saved value ({', '.join(sorted(allowed))})"
    return ""


class _DecoderEval(TermEval):
    """TermEval over Rust values bound to names (r, beta_post names, saved names)."""

    def __init__(self, env: dict, N):
        super().__init__(CInputs(None, env, {}, {}, [], "dec."), N)

    def ev(self, t, state):
        if isinstance(t, dsl.Const):
            return _wide(super().ev(t, state))
        if isinstance(t, dsl.Arith):
            a, b = _wide(self.ev(t.a, state)), _wide(self.ev(t.b, state))
            from .semantics import int_arith
            return int_arith(t.op, IntV(a.term, 128, True), IntV(b.term, 128, True), self._require)
        if isinstance(t, dsl.If):
            c = self.pred(t.p, state)
            a, b = self.ev(t.a, state), self.ev(t.b, state)
            if isinstance(a, IntV) and isinstance(b, IntV) and (a.bits, a.signed) != (b.bits, b.signed):
                a, b = _wide(a), _wide(b)
            from .values import ite_val
            return ite_val(c, a, b)
        if isinstance(t, dsl.Unwrap):
            v = self.ev(t.e, state)
            if isinstance(v, OptV):
                return v.val
            if isinstance(v, ResV):
                return v.okv
            raise ValueError(f"Unwrap of a non-Option value: {dsl.pretty(t)}")
        if isinstance(t, dsl.Len):
            v = self.ev(t.s, state)
            if not isinstance(v, SeqV):
                raise ValueError(f"Len of a non-sequence: {dsl.pretty(t)}")
            return IntV(v.len, 64, False)
        if isinstance(t, dsl.Field):
            v = self.ev(t.e, state)
            if isinstance(t.index, int):
                return v.items[t.index]
            return v.fields[t.index]
        return super().ev(t, state)

    def pred(self, p, state):
        if isinstance(p, dsl.Cmp):
            a, b = self.ev(p.a, state), self.ev(p.b, state)
            if isinstance(a, IntV) and isinstance(b, IntV):
                x, y = _wide(a).term, _wide(b).term
                return {"==": x == y, "!=": x != y, "<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[p.op]
        if isinstance(p, dsl.IsSome):
            v = self.ev(p.e, state)
            if isinstance(v, OptV):
                return v.some
            if isinstance(v, ResV):
                return v.ok
            raise ValueError(f"IsSome of a non-Option value: {dsl.pretty(p)}")
        return super().pred(p, state)


def _wide(v):
    """An integer as a 128-bit signed value (mathematical integers for 64-bit and narrower)."""
    from .rustfront import LitV
    if isinstance(v, LitV):
        return IntV(z3.BitVecVal(v.value, 128), 128, True)
    if isinstance(v, IntV) and v.bits < 128:
        return IntV((z3.SignExt if v.signed else z3.ZeroExt)(128 - v.bits, v.term), 128, True)
    return v


def _math_eq(a, b, N):
    """Equality of a decoded value and an observed one; integers as mathematical integers."""
    from .rustfront import LitV
    if isinstance(a, LitV):
        a = IntV(z3.BitVecVal(a.value, 128), 128, True)
    if isinstance(b, LitV):
        b = IntV(z3.BitVecVal(b.value, 128), 128, True)
    if isinstance(a, BoolV) and isinstance(b, IntV):
        a, b = b, a
    if isinstance(a, IntV) and isinstance(b, BoolV):
        return z3.If(b.term, a.term == 1, a.term == 0)       # a C truth value decoded from a bool: 1 / 0
    if isinstance(a, IntV) and isinstance(b, IntV):
        wa = (z3.SignExt if a.signed else z3.ZeroExt)(130 - a.bits, a.term)
        wb = (z3.SignExt if b.signed else z3.ZeroExt)(130 - b.bits, b.term)
        return wa == wb
    if isinstance(a, StructV) and isinstance(b, StructV):
        if set(a.fields) != set(b.fields):
            raise ValueError(f"decoded struct fields {sorted(a.fields)} differ from {sorted(b.fields)}")
        return z3.And([_math_eq(a.fields[f], b.fields[f], N) for f in a.fields] or [z3.BoolVal(True)])
    if isinstance(a, TupleV) and isinstance(b, StructV):
        a = StructV(b.name, dict(zip(b.fields, a.items)))
        return _math_eq(a, b, N)
    return val_eq(a, b, N)


@dataclass
class Decoder:
    point: str            # entry point E, or f@K
    ep: str               # the entry point / client whose observations are decoded
    callee: str | None    # f for a cut point
    terms: dict           # observation key -> decoder term


def decoders(cx) -> list:
    from .syntax import parse_term
    out = []
    for point, spec_ in (getattr(cx.project, "decoders", None) or {}).items():
        callee, ep = point.split("@", 1) if "@" in point else (None, point)
        terms = {k: parse_term(v, cx.structs) if isinstance(v, str) else v for k, v in spec_.items()}
        out.append(Decoder(point, ep, callee, terms))
    return out


def _decoder_env(cx, d: Decoder, betas: list, saved: list) -> dict:
    m = cx.contracts[d.callee or d.ep]
    env = {"r": betas[0]}
    env.update({n: v for n, v in zip(m.gamma_post, betas[1:])})
    env.update(saved)
    return env


def _observed(cx, side_inputs, out, key: str, obs: list, m_ep=None):
    """The observed value named by decoder key `key` (`ret`, `ret.f.g`, or a pointer parameter:
    its post-state contents over the extent requires gives it, else the whole region)."""
    from .checks import _regions_of, _InputsSide
    head, *path = key.split(".")
    if head not in obs:
        raise ValueError(f"decoder key {key}: {head} is not an observation ({', '.join(obs)})")
    if head == "ret":
        v = out.value
        for f in path:
            v = v.fields[f]
        return v
    rs = _regions_of(_InputsSide(side_inputs), head)
    if len(rs) != 1:
        raise ValueError(f"decoder key {key}: observed parameter with {len(rs)} regions")
    info = side_inputs.regions[rs[0]]
    n = extent(m_ep, side_inputs, head) if m_ep is not None else None
    return SeqV(out.post[rs[0]], u64(0), info.size if n is None else n, info.elem.bits, info.elem.signed)


def _decode_goal(cx, d: Decoder, obs, side_inputs, out, betas, saved, N, m_ep=None):
    ev = _DecoderEval(_decoder_env(cx, d, betas, saved), N)
    cs = []
    for key, t in d.terms.items():
        got = ev.ev(t, None)
        want = _observed(cx, side_inputs, out, key, obs, m_ep)
        if isinstance(want, SeqV) and not isinstance(got, SeqV):   # a one-cell observation: its cell
            cs.append(z3.And(want.len == 1, _math_eq(got, IntV(want.at(u64(0)), want.elem_bits, want.elem_signed), N)))
        else:
            cs.append(_math_eq(got, want, N))
    return z3.And(cs) if cs else z3.BoolVal(True)


def _covered(cx, d: Decoder, o: str) -> bool:
    """Does δ give observation o: the key o itself, or (for a struct return) every leaf field?"""
    from .cfront import leaf_paths
    if o in d.terms:
        return True
    t = cx.prog[d.ep].ret
    if o != "ret" or not isinstance(t, CStruct):
        return False
    keys = [tuple(k.split(".")[1:]) for k in d.terms if k.split(".")[0] == "ret"]
    return all(any(path[:len(k)] == k for k in keys) for path, _ in leaf_paths(t))


def check_decoder(cx, d: Decoder):
    """δ(β_out(C(x)), s(x)) = Obs(C(x)) for every x in D: bounded, then for all sizes (summary
    route at an entry point, propagation at a cut point). A decoder that cannot be evaluated is
    reported as such; it never falsifies the mapping (affected = [])."""
    from .checks import Finding
    try:
        return _check_decoder(cx, d)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        return Finding("D", f"decoder:{d.point}", False, "decoder can be evaluated", f"{type(e).__name__}: {e}")


def _check_decoder(cx, d: Decoder):
    from . import checks
    from .checks import Finding, Side, _run_entry, _show, _solve
    subject = f"decoder:{d.point}"
    client = cx.project.clients.get(d.ep)
    obs = client.observations if client else cx.project.observations.get(d.ep, ["ret"])
    m_ep = client.adapter() if client else cx.contracts.get(d.ep)
    owner = d.callee or d.ep
    if m_ep is None or owner not in cx.contracts:
        return Finding("D", subject, False, "decoder can be checked", "no contract for the decoded point")
    terms = saved_terms(cx, d.ep) or []
    m = cx.contracts[owner]
    allowed = {"r"} | set(m.gamma_post) | {n for n, _ in terms}
    ob = (f"final decoder at {d.point}: δ(beta_{owner}, s(x)) = Obs_{d.ep} ({', '.join(obs)}); "
          "δ alone does not establish internal adequacy (constraint 3 inside the program is the D-cuts)")
    missing = [o for o in obs if not _covered(cx, d, o)]
    for key, t in d.terms.items():
        why = decoder_guard(t, allowed)
        if why:
            return Finding("D", subject, False, ob, f"δ rejected by the syntactic guard: {why}")
    if missing:
        return Finding("D", subject, False, ob, f"δ does not give every observation: missing {', '.join(missing)}")
    side = Side(cx, d.ep, "")
    D = side.domain(m_ep)
    sv = saved_values(terms, side.ev())
    sv_side = side.ev()
    for _, t in terms:
        sv_side.ev(t, "pre")
    if sv_side.side and _solve(D, z3.Not(z3.And([c for c, _ in sv_side.side]))) is not None:
        return Finding("D", subject, False, ob, "the saved state reads memory that requires does not make valid")
    saved = dict(zip([n for n, _ in terms], sv))
    if d.callee is None:
        runner = _run_entry(cx, side)
    else:
        effects = checks._has_effects(cx.prog[d.callee])
        runner = _run_entry(cx, side, cut=(d.callee, 0), effects=effects)
    paths = side.paths(D, runner)
    reached = False
    for p in paths:
        if p.outcome.kind != "ret":
            continue
        if d.callee is None:
            betas = side.beta(m, p.outcome)
        else:
            cap = p.outcome.captured
            if cap is None:
                continue
            if len(cap) == 4:
                betas, _ = checks._beta_transition(cx, d.callee, m, *cap, p.outcome.regions)
            else:
                betas = [checks._beta_at(cx, d.callee, m, *cap)]
        reached = True
        goal = _decode_goal(cx, d, obs, side.inputs, p.outcome, betas, saved, cx.N, m_ep)
        mdl = _solve(D, p.cond, z3.Not(goal))
        if mdl is not None:
            ev = _DecoderEval(_decoder_env(cx, d, betas, saved), cx.N)
            return Finding("D", subject, False, ob, "δ does not reproduce the observations",
                           {"inputs": side.describe(mdl), f"beta_{owner}": _show(betas, mdl),
                            "saved": {n: _show([v], mdl) for n, v in saved.items()},
                            "decoded": {k: _show([ev.ev(t, None)], mdl) for k, t in d.terms.items()},
                            "observed": {k: _show([_observed(cx, side.inputs, p.outcome, k, obs, m_ep)], mdl)
                                         for k in d.terms}})
    bound = any(p.outcome.kind == "bound" for p in paths)
    f = Finding("D", subject, True, ob, "" if reached else "the decoded point is not reached",
                exhaustive=reached and not bound and cx.exhaustive(*([d.ep] + ([d.callee] if d.callee else []))))
    if not f.exhaustive:
        _prove_decoder(cx, f, d, obs, m_ep, m, terms)
    f.detail = (f.detail + " " if f.detail else "") + f"[{saved_note(cx, d.ep)}]"
    return f


def _prove_decoder(cx, f, d: Decoder, obs, m_ep, m, terms) -> None:
    from . import checks, product
    try:
        if d.callee is None:     # entry point: its own proved summary, an arbitrary outcome
            r = checks._summary(cx, d.ep)
            if not r.obligations or not m.obligations:
                raise _NotProved(f"no proved summary of {d.ep}")
            fn = cx.prog[d.ep]
            inp = product.unbounded_inputs(fn, "dx.")
            out = checks._fresh_outcome(fn, inp, "dx.")
            ev = TermEval(inp, None)
            D = z3.And([ev.pred(x, "pre") for x in m.domain] or [z3.BoolVal(True)])
            obl = z3.And([TermEval(inp, None, post_mem=out.post, ret=out.value).pred(o, None) for o in m.obligations])
            betas = checks._beta_u(cx, m, inp, out)
            saved = dict(zip([n for n, _ in terms], saved_values(terms, ev)))
            goal = _decode_goal(cx, d, obs, inp, out, betas, saved, None, m_ep)
            if not _unsat([D, obl, z3.Not(goal)]):
                raise _NotProved("the summary does not determine the decoded observations")
            how = "the summary " + "; ".join(dsl.pretty(o) for o in m.obligations)
        else:
            if _loops_in(cx.prog, d.ep):
                raise _NotProved(f"{d.ep} has a loop of its own")
            summarized, why = _summarized(cx, d.ep, [d.callee])
            if summarized is None:
                raise _NotProved(why)
            inp = product.unbounded_inputs(cx.prog[d.ep], "dk.")
            D, runs, used = _propagation_runs(cx, d.ep, m_ep, (d.callee, 0), (1,), inp, summarized)
            if not any(o.captured is not None and not _unsat([D, *pc]) for pc, o in runs[1]):
                raise _NotProved("no consistent path reaches the decoded call (vacuous)")
            saved = dict(zip([n for n, _ in terms], saved_values(terms, TermEval(inp, None))))
            for pc, o in runs[1]:
                if o.captured is None:
                    continue
                goal = _decode_goal(cx, d, obs, inp, o, o.captured, saved, None, m_ep)
                if not _unsat([D, *pc, z3.Not(goal)]):
                    raise _NotProved("the propagated observations are not those decoded")
            how = "propagation through " + "; ".join(f"{n}: {h}" for n, h, _ in used)
    except _NotProved as e:
        f.detail = (f.detail + " " if f.detail else "") + f"(bounded only: {e})"
        return
    except Exception as e:      # noqa: BLE001 (as in prove_cut)
        f.detail = (f.detail + " " if f.detail else "") + f"(unbounded decoder proof not finished: {type(e).__name__})"
        return
    f.exhaustive = f.proved = True
    f.detail = f"proved for all input sizes ({how})"


def check_decoders(cx) -> list:
    from .checks import Finding, _memo
    out = []
    try:
        ds = decoders(cx)
    except Exception as e:      # noqa: BLE001 (malformed decoder text)
        return [Finding("D", "decoder", False, "decoders parse", str(e))]
    for d in ds:
        from .checks import _reached
        deps = [x for x in (d.ep, d.callee) if x in cx.state.functions] + _reached(cx, d.ep)
        out.append(_memo(cx, "D", f"decoder:{d.point}", deps, lambda d=d: check_decoder(cx, d),
                         extra=[repr(sorted((k, dsl.pretty(t)) for k, t in d.terms.items())),
                                repr(getattr(cx.project, "saved", {}).get(d.ep))]))
    return out

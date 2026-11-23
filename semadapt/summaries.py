"""Single-run summaries: a contract's obligations, memory safety and definedness, for every input size.

A contract's `obligations` (e.g. `Return == Sum(Pre(Slice(d, n))) as u32`, `Frame(Slice(a, n))`,
`Post(Slice(dst, n)) == Pre(Slice(src, n))`) describe every transition of the C function under
`requires`. Check A verifies them by bounded path enumeration. This module proves them, and
the rest of check A (no undefined behaviour, alpha/beta read only valid memory), for all input
sizes: any number of loops, in sequence or nested.

Loop cutting (`CutInterp`): every loop L is cut at its head. On arrival the state vector
(L's modified locals, writable memory) is recorded, then replaced by fresh head symbols H_L,
and execution continues with one iteration. A path ends at a back edge (one iteration of
the innermost loop it is in), a return, or undefined behaviour, and records the cuts it
passed. A cut's invariant may be assumed for the rest of the path: H_L stands for the state
at the last visit of L's head, and the path from there on is a real execution. So with
pc the path condition and Inv_passed the invariants of the cuts passed before a point:

    entry into L   pc[:arrival] ∧ Inv_passed ⇒ Inv_L(state at arrival)
    back edge of L pc ∧ Inv_passed ⇒ Inv_L(state after the iteration)
    return         pc ∧ Inv_passed ⇒ obligations, valid reads of beta
    UB             pc ∧ Inv_passed unsatisfiable

Calls to functions with loops use the callee's proved summary instead of its body: the
callee's precondition must hold at the call (otherwise the call is undefined behaviour),
the result and the memory behind its non-const pointer arguments are fresh, and its
obligations are assumed. Loop-free callees are inlined.

Invariants are found by Houdini over templates instantiated from the head state:
    v <= p                       a loop-modified integer bounded by an integer parameter
    v < e, v <= e, e1 <= e2      bounds from the loop guard e1 < e2 (e.g. j < n - i)
    v = p, region unchanged      locals equal to parameters, memory the loop does not change
    acc = Sum(r[0:i]) as acc     prefix aggregate (wrapping: the C accumulator's own width)
    w[0:i] = r[0:i]              prefix copy
    w[i:] unchanged              suffix frame of a written region
    acc = acc0 + Sum(r[0:i])     the same, continuing from the value acc0 at loop entry
and the contract's proposed `invariants` (checked like the templates, never trusted). If these
do not prove the contract, a second Houdini stage adds the families of `invariants.py` to the
survivors: overflow bounds lo·i <= acc <= hi·i, the exact prefix sum acc = Sum(r[0:i]) and entry
index bounds i0 <= i; and, when obligations failed, frames ∀k ∉ [i0, i). w[k] = w0[k],
permutations ∀v. Count(w[0:n], v) = Count(w0[0:n], v) and prefix maps ∀k < i. w[k] = F(r[k]).
Goals ∀x. P with spec terms in P are skolemized so that lemmas are instantiated at them.
Spec functions (`spec.py`) enter only through instances of lemmas proved by induction.

Termination is proved per loop with a ranking function (`invariants.py`, r(h') <u r(h) on
every back edge under the invariants); `SummaryResult.terminates` records it. When it fails,
termination is an assumption (the obligations are then partial correctness), reported by
`checks.model_assumptions`. Assumed: pointer parameters address disjoint regions.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import z3

from . import deadline, invariants, spec
from .cfront import (CInputs, CInterp, CUnsupported, UBSignal, _Break, _Continue, input_pointers, pointer_values,
                     sym_struct)
from .engine import Infeasible, Outcome, explore
from .semantics import TermEval
from .types import CInt, CStruct, CVoid
from .values import IntV, PtrV, StructV, UnitV

SOLVER_TIMEOUT_MS = 30000     # per query; summaries run under their own budget (checks.SUMMARY_TIMEOUT_S)


@dataclass
class SummaryResult:
    proved: bool                       # obligations, definedness and valid reads, for all input sizes
    obligations: bool = False          # the obligations alone (enough for the summary route)
    invariant: list = field(default_factory=list)
    reason: str = ""
    terminates: bool = False           # every loop has a ranking function, callees terminate, no recursion
    ranking: list = field(default_factory=list)       # per loop: "L0: n - i" (or why none was found)
    proposed: list = field(default_factory=list)      # [(invariant text, "kept at L0" | "rejected: ...")]


_SK = [0]


def _skolem(goal):
    """`goal` with each universally quantified conjunct (under And / the right of Implies) whose
    body applies a spec function replaced by its body at fresh constants. hyps ∧ ¬goal and
    hyps ∧ ¬skolem(goal) are equisatisfiable (the quantifiers sit in negative position), and the
    fresh ground spec terms are what `spec.instances` instantiates lemmas at."""
    if z3.is_and(goal):
        return z3.And([_skolem(c) for c in goal.children()])
    if z3.is_implies(goal):
        return z3.Implies(goal.arg(0), _skolem(goal.arg(1)))
    if z3.is_quantifier(goal) and goal.is_forall() and _has_spec(goal.body()):
        _SK[0] += 1
        cs = [z3.Const(f"sk{_SK[0]}!{goal.var_name(i)}", goal.var_sort(i)) for i in range(goal.num_vars())]
        return _skolem(z3.substitute_vars(goal.body(), *reversed(cs)))
    return goal


def _has_spec(t) -> bool:
    todo, seen = [t], set()
    while todo:
        x = todo.pop()
        if x.get_id() in seen or not z3.is_app(x):
            continue
        seen.add(x.get_id())
        if spec.family_of_app(x) is not None:
            return True
        todo.extend(x.children())
    return False


SEEDS = (0, 7)                 # an `unknown` is retried once with another random seed


def _valid(hyps, goal) -> bool:
    """hyps ⇒ goal, with the spec lemma instances of every term involved. Only `unsat` proves;
    an `unknown` (z3's search can depend on its random seed and on earlier queries in the
    process) is retried with another seed, which cannot turn a false claim into a proof."""
    deadline.check()
    fs = list(hyps) + [z3.Not(_skolem(goal))]
    inst = spec.instances(fs)
    for seed in SEEDS:
        s = z3.Solver()
        s.set("timeout", deadline.ms_left(SOLVER_TIMEOUT_MS))
        s.set("random_seed", seed)
        s.add(*fs, *inst)
        r = s.check()
        if r != z3.unknown:
            return r == z3.unsat
        deadline.check()
    return False


RANKING_TIMEOUT_MS = 1000      # per ranking VC
RANKING_BUDGET_S = 3.0         # per loop; a loop not ranked within it keeps `terminates` assumed
RANKING_FULL = 8               # candidates retried with the (quantified) invariants as hypotheses


def _scalar_part(fs) -> list:
    """The conjuncts of `fs` that mention no array (memory) term."""
    out = []
    for f in fs:
        if z3.is_and(f):
            out += _scalar_part(f.children())
            continue
        todo, seen, arr = [f], set(), False
        while todo and not arr:
            x = todo.pop()
            if x.get_id() in seen:
                continue
            seen.add(x.get_id())
            arr = z3.is_array(x) or z3.is_quantifier(x)
            if z3.is_app(x):
                todo.extend(x.children())
        if not arr:
            out.append(f)
    return out


def _valid_within(hyps, goal, ms) -> bool:
    deadline.check()
    fs = list(hyps) + [z3.Not(goal)]
    s = z3.Solver()
    s.set("timeout", min(ms, deadline.ms_left(ms)))
    s.add(*fs, *spec.instances(fs))
    return s.check() == z3.unsat


def _unsat(*fs) -> bool:
    return _valid(list(fs), z3.BoolVal(False))


def _And(cs):
    cs = list(cs)
    return z3.And(cs) if cs else z3.BoolVal(True)


def _subst(term, head, vec):
    return z3.substitute(term, *[(h, v) for (_, h), (_, v) in zip(head, vec) if not h.eq(v)])


def _candidates(head, inputs) -> list:
    """Template instances over the loop-head state (see the module docstring)."""
    ints = [(k, t) for k, t in head if not k.startswith("mem:") and z3.is_bv(t)]
    mems = [(k[4:], t) for k, t in head if k.startswith("mem:")]
    params = [(n, v) for n, v in inputs.args.items() if isinstance(v, IntV)]
    ptrs = [(n, v) for n, v in input_pointers(inputs) if v.region in inputs.mem and v.region in inputs.regions]
    idx = [(k, t) for k, t in ints if t.size() == 64]
    out = []
    for k, t in ints:
        for pn, pv in params:
            if pv.term.size() == t.size():
                out.append((f"{k} <= {pn}", z3.ULE(t, pv.term) if not pv.signed else t <= pv.term))
            if pn == k and pv.term.size() == t.size():
                out.append((f"{k} = parameter", t == pv.term))
    for r, t in mems:
        if r in inputs.mem and inputs.mem[r].sort() == t.sort():
            out.append((f"{r} unchanged", t == inputs.mem[r]))
    for ka, ta in ints:
        for ki, ti in idx:
            if ka == ki:
                continue
            for pn, pv in ptrs:
                info = inputs.regions[pv.region]
                fam = spec.family(info.elem.bits, info.elem.signed)
                total = fam.sum(inputs.mem[pv.region], pv.off, ti)
                out.append((f"{ka} = Sum({pn}[0:{ki}]) as {ta.size()} bits",
                            ta == z3.Extract(ta.size() - 1, 0, total)))
    k = z3.BitVec("inv!k", 64)
    for w, tw in mems:
        for ki, ti in idx:
            if w in inputs.mem:   # (a heap block allocated by the function has no pre-state)
                out.append((f"{w}[{ki}:] unchanged",
                            z3.ForAll([k], z3.Implies(z3.ULE(ti, k), tw[k] == inputs.mem[w][k]))))
            for pn, pv in ptrs:
                if pv.region == w or inputs.mem[pv.region].sort() != tw.sort():
                    continue
                out.append((f"{w}[0:{ki}] = {pn}[0:{ki}]",
                            z3.ForAll([k], z3.Implies(z3.ULT(k, ti), tw[k] == inputs.mem[pv.region][pv.off + k]))))
    return out


class _BackEdge(Exception):
    pass


class CutInterp(CInterp):
    """CInterp that cuts every loop of the function under proof at its head (see the module
    docstring) and replaces calls to functions with loops by their summaries."""

    def __init__(self, prog, ctx, mem, regions, tag, loops: dict, callees: dict):
        super().__init__(prog, ctx, mem, regions)
        self.tag = tag
        self.loops = loops          # id(loop body) -> (loop index, modified names)
        self.callees = callees      # name -> contract (Adapter) with a proved summary
        self.cuts: list = []        # [{"loop", "k", "entry", "head"}] in path order
        self.end = None             # ("back", loop index, state vector)
        self.ncalls = 0
        self.signs: dict = {}       # state-vector key -> signedness of the integer

    def _cells(self):
        out = {}
        for scope in self.scopes:
            out.update(scope)
        return out

    def _leaves(self, prefix, v):
        if isinstance(v, IntV):
            self.signs[prefix] = v.signed
            return [(prefix, v.term)]
        if isinstance(v, PtrV):
            self.signs[prefix + "@off"] = False
            return [(prefix + "@off", v.off)]
        if isinstance(v, StructV):
            return [x for f in sorted(v.fields) for x in self._leaves(f"{prefix}.{f}", v.fields[f])]
        raise CUnsupported(f"loop-modified local of kind {type(v).__name__}")

    def _fresh(self, name, v):
        if isinstance(v, IntV):
            return IntV(z3.BitVec(name, v.bits), v.bits, v.signed)
        if isinstance(v, PtrV):
            return PtrV(v.region, z3.BitVec(name + "@off", 64), v.null, v.elem, v.const)
        if isinstance(v, StructV):
            return StructV(v.name, {f: self._fresh(f"{name}.{f}", x) for f, x in v.fields.items()})
        raise CUnsupported(f"loop-modified local of kind {type(v).__name__}")

    def _mem_keys(self):
        return sorted(k for k in self.mem if k not in self.readonly and not k.startswith("@"))

    def state(self, modified):
        cells = self._cells()
        vec = [x for name in sorted(modified) if name in cells for x in self._leaves(name, cells[name][0])]
        return vec + [("mem:" + k, self.mem[k]) for k in self._mem_keys()]

    def _havoc(self, lid, modified):
        cells = self._cells()
        for name in modified:
            if name in cells:
                cells[name][0] = self._fresh(f"{self.tag}h{lid}!{name}", cells[name][0])
        for k in self._mem_keys():
            a = self.mem[k]
            self.mem[k] = z3.Array(f"{self.tag}h{lid}!mem!{k}", a.domain(), a.range())

    def _loop(self, cond, body, step, test_first=True):
        cut = self.loops.get(id(body)) if self.depth == 1 else None
        if cut is None:
            return super()._loop(cond, body, step, test_first)
        lid, modified = cut
        if any(c["loop"] == lid for c in self.cuts):
            raise CUnsupported("a loop head reached twice on one path")
        rec = {"loop": lid, "k": len(self.ctx.pc), "entry": self.state(modified)}
        self._havoc(lid, modified)
        rec["head"] = self.state(modified)
        cells = self._cells()
        rec["locals"] = {n: cells[n][0] for n in modified if n in cells}
        rec["guard"] = self._guard_operands(cond)
        self.cuts.append(rec)
        if test_first and cond is not None and not self.ctx.branch(self.cond(cond)):
            return
        try:
            self.exec(body)
        except _Break:
            return
        except _Continue:
            pass
        if step is not None:
            self.eval(step)
        if not test_first and not self.ctx.branch(self.cond(cond)):
            return
        self.end = ("back", lid, self.state(modified))
        if [k for k, _ in self.end[2]] != [k for k, _ in rec["head"]]:
            raise CUnsupported("memory allocated inside a loop")
        raise _BackEdge()

    def _guard_operands(self, cond):
        """[(text, IntV)] for the operands of a side-effect-free comparison guard, at the head."""
        from pycparser import c_ast, c_generator
        from .product import _assigned
        if not isinstance(cond, c_ast.BinaryOp) or cond.op not in ("<", "<=", ">", ">=", "!=") or _assigned(cond):
            return []
        gen = c_generator.CGenerator()
        out = []
        for e in (cond.left, cond.right):
            try:
                v = self.eval(e)
            except (CUnsupported, UBSignal, KeyError, TypeError):
                return []
            if not isinstance(v, IntV):
                return []
            out.append((gen.visit(e), v))
        return out

    def call(self, name, args):
        if name in self.callees and self.depth >= 1:
            return self._summarized_call(name, args)
        return super().call(name, args)

    def _summarized_call(self, name, args):
        fn, m = self.prog[name], self.callees[name]
        self.ncalls += 1
        tag = f"{self.tag}c{self.ncalls}.{name}."
        actual = {p: self.coerce(a, t) for (p, t), a in zip(fn.params, args)}
        inputs = CInputs(fn, actual, self.mem, self.regions, [], tag)
        pre = TermEval(inputs, None)
        D = _And(pre.pred(d, "pre") for d in m.domain)
        if not self.ctx.branch(D):
            self.ub(f"the precondition of {name} may fail at this call")
        written = set()
        for (p, t), a in zip(fn.params, actual.values()):
            if isinstance(a, PtrV) and a.region is not None and not getattr(t, "const", False):
                written |= {k for k in self._mem_keys() if k == a.region or k.startswith(a.region + ".")}
            for _, q in pointer_values(p, a):   # blocks reached through pointer fields (const or not)
                if q.region is None:
                    continue
                blocks = self.field_targets(q.region) | ({q.region} if q is not a and not q.const else set())
                written |= {k for k in self._mem_keys() for b in blocks if k == b or k.startswith(b + ".")}
        post = dict(self.mem)
        for k in written:
            post[k] = z3.Const(f"{tag}post!{k}", self.mem[k].sort())
        if isinstance(fn.ret, CInt):
            ret = IntV(z3.BitVec(f"{tag}ret", fn.ret.bits), fn.ret.bits, fn.ret.signed)
        elif isinstance(fn.ret, CStruct):
            ret = sym_struct(fn.ret, f"{tag}ret")
        elif isinstance(fn.ret, CVoid):
            ret = UnitV()
        else:
            raise CUnsupported(f"summary of {name}: return type {fn.ret}")
        gev = TermEval(inputs, None, pre_mem=self.mem, post_mem=post, ret=ret)
        if not self.ctx.branch(_And(gev.pred(o, None) for o in m.obligations)):
            raise Infeasible()           # assume the callee's summary
        self.mem = post
        return ret


@dataclass
class Paths:
    heads: dict = field(default_factory=dict)    # loop index -> [(key, head symbol)]
    entry: list = field(default_factory=list)    # (loop, hyps-builder cuts, pc prefix, state at arrival)
    back: list = field(default_factory=list)     # (loop, cuts, pc, state after the iteration)
    ret: list = field(default_factory=list)      # (cuts, pc, Outcome)
    ub: list = field(default_factory=list)       # (cuts, pc, message)
    first_entry: dict = field(default_factory=dict)   # loop -> state at arrival, when the same on every path
    guards: dict = field(default_factory=dict)        # loop -> [(text, IntV)] guard operands at the head
    locals: dict = field(default_factory=dict)        # loop -> {name: value at the head}
    signs: dict = field(default_factory=dict)         # state-vector key -> signedness


def _explore(prog, inputs, fname, D, loop_cap, callees) -> Paths:
    from .product import _assigned, _loops
    loops = {}
    for i, lp in enumerate(_loops(prog[fname].body)):
        loops[id(lp.stmt)] = (i, _assigned(lp.stmt) | _assigned(lp.cond) | _assigned(getattr(lp, "next", None)))

    def run(ctx):
        it = CutInterp(prog, ctx, inputs.mem, inputs.regions, "s.", loops, callees)
        try:
            v = it.call(fname, [inputs.args[n] for n, _ in inputs.fn.params])
            out = Outcome("ret", v, post=it.mem)
        except _BackEdge:
            out = Outcome("back")
        except UBSignal as e:
            out = Outcome("ub", post=it.mem, msg=str(e))
        out.cuts, out.end = it.cuts, it.end
        out.regions = it.regions
        ps.signs.update(it.signs)
        return out

    ps = Paths()
    entries = {}
    for p in explore(run, [D], loop_cap=loop_cap, merge=False):
        o = p.outcome
        if o.kind == "bound":
            raise CUnsupported("a loop outside the cut ones exceeded the bound")
        cuts = [(c["loop"], c["k"]) for c in o.cuts]
        for j, c in enumerate(o.cuts):
            lid = c["loop"]
            if lid not in ps.heads:
                ps.heads[lid] = c["head"]
            elif [k for k, _ in ps.heads[lid]] != [k for k, _ in c["head"]]:
                raise CUnsupported("loop-head state differs between paths")
            ps.entry.append((lid, cuts[:j], p.pc[:c["k"]], c["entry"]))
            ps.guards.setdefault(lid, c["guard"])
            ps.locals.setdefault(lid, c["locals"])
            entries.setdefault(lid, []).append(c["entry"])
        if o.kind == "back":
            ps.back.append((o.end[1], cuts, p.pc, o.end[2]))
        elif o.kind == "ret":
            ps.ret.append((cuts, p.pc, o))
        elif o.kind == "ub":
            ps.ub.append((cuts, p.pc, o.msg))
    for lid, vecs in entries.items():
        if all(all(a.eq(b) for (_, a), (_, b) in zip(vecs[0], v)) for v in vecs[1:]):
            ps.first_entry[lid] = vecs[0]
    return ps


def _hyps(D, pc, cuts, inv: dict):
    return [D, _And(pc)] + [inv[lid] for lid, _ in cuts if lid in inv]


def _houdini(ps: Paths, D, cands: dict) -> dict:
    """Multi-loop Houdini: drop candidates refuted at some entry or back edge, until stable."""
    kept = {lid: list(cs) for lid, cs in cands.items()}
    changed = True
    while changed:
        changed = False
        inv = {lid: _And(c for _, c in cs) for lid, cs in kept.items()}
        for lid, cs in kept.items():
            head = ps.heads[lid]
            vcs = [(_hyps(D, pc, cuts, inv), vec) for l, cuts, pc, vec in ps.entry if l == lid] + \
                  [(_hyps(D, pc, cuts, inv), vec) for l, cuts, pc, vec in ps.back if l == lid]
            survivors = list(cs)
            for h, vec in vcs:      # the whole conjunction first; one by one only if it fails
                if survivors and not _valid(h, _subst(_And(c for _, c in survivors), head, vec)):
                    survivors = [(n, c) for n, c in survivors if _valid(h, _subst(c, head, vec))]
            if len(survivors) != len(cs):
                kept[lid] = survivors
                changed = True
                break   # re-derive the hypotheses (other loops' invariants) before going on
    return kept


def _guard_bounds(head, guard) -> list:
    """For a guard e1 < e2 (or <=, >, >=, !=): v < e and v <= e for every loop-modified integer v
    and guard operand e of the same width, and e1 <= e2 itself (the guard, weakened, at the head)."""
    if len(guard) != 2:
        return []
    out = []
    (t1, e1), (t2, e2) = guard
    if e1.bits == e2.bits:
        le = (lambda a, b: a <= b) if e1.signed else z3.ULE
        out += [(f"{t1} <= {t2}", le(e1.term, e2.term)), (f"{t2} <= {t1}", le(e2.term, e1.term))]
    ints = [(k, t) for k, t in head if not k.startswith("mem:") and z3.is_bv(t)]
    for text, e in guard:
        lt, le = ((lambda a, b: a < b), (lambda a, b: a <= b)) if e.signed else (z3.ULT, z3.ULE)
        for k, t in ints:
            if t.size() == e.bits and not t.eq(e.term):
                out += [(f"{k} < {text}", lt(t, e.term)), (f"{k} <= {text}", le(t, e.term))]
    return out


def _entry_relative(head, first_entry, inputs) -> list:
    """acc = acc0 + Sum(r[0:i]) for a loop entered with the same acc0 on every path."""
    if not first_entry:
        return []
    out = []
    at = dict(first_entry)
    ints = [(k, t) for k, t in head if not k.startswith("mem:") and z3.is_bv(t)]
    idx = [(k, t) for k, t in ints if t.size() == 64]
    ptrs = [(n, v) for n, v in input_pointers(inputs) if v.region in inputs.mem and v.region in inputs.regions]
    for ka, ta in ints:
        a0 = at.get(ka)
        if a0 is None or z3.is_bv_value(z3.simplify(a0)):
            continue
        for ki, ti in idx:
            if ki == ka:
                continue
            i0 = at.get(ki)
            for pn, pv in ptrs:
                info = inputs.regions[pv.region]
                fam = spec.family(info.elem.bits, info.elem.signed)
                lo = i0 if i0 is not None else z3.BitVecVal(0, 64)
                part = fam.sum(inputs.mem[pv.region], pv.off + lo, ti - lo)
                out.append((f"{ka} = {ka}@entry + Sum({pn}[{ki}@entry:{ki}]) as {ta.size()} bits",
                            ta == a0 + z3.Extract(ta.size() - 1, 0, part)))
    return out


def prove(prog, fname: str, m, loop_cap: int = 8, callee=None, proposals=(), callee_terminates=None,
          complete: bool = False) -> SummaryResult:
    """Prove contract `m`'s obligations (and definedness, valid reads) for every input size.

    `callee(name)` returns the contract of a callee whose summary is proved (or None); calls
    to functions with loops need one. `proposals`: [(text, parsed DSL predicate)] proposed
    invariants (extra Houdini candidates). `callee_terminates(name)`: whether a looping
    callee's summary proved termination (needed to claim termination of `fname`). `complete`:
    run Houdini's second stage even when the first one suffices (reports the strongest invariant)."""
    from .product import _loops
    fn = prog[fname]
    callees = {}
    for c in _called(prog, fname, set()):
        if _loops(prog[c].body):
            cm = callee(c) if callee is not None else None
            if cm is None:
                return SummaryResult(False, reason=f"callee {c} has a loop and no proved summary")
            callees[c] = cm
    try:
        inputs = product_inputs(fn)
        ev = TermEval(inputs, None)
        D = _And(ev.pred(d, "pre") for d in m.domain)
        for t in m.alpha.values():
            ev.ev(t, "pre")
        reads0 = all(_valid([D], c) for c, _ in ev.side)
        ps = _explore(prog, inputs, fname, D, loop_cap, callees)
        unevaluable, basic, bounds, shapes = {}, {}, {}, {}
        for lid, head in ps.heads.items():
            prop, bad = invariants.proposed(list(proposals), head, ps.locals.get(lid, {}), inputs)
            for t, why in bad.items():
                unevaluable.setdefault(t, []).append(f"L{lid}: {why}")
            basic[lid] = prop + _candidates(head, inputs) + _guard_bounds(head, ps.guards.get(lid, [])) \
                + _entry_relative(head, ps.first_entry.get(lid), inputs)
            backs = [vec for l, _, _, vec in ps.back if l == lid]
            fr = invariants.frames(head, ps.first_entry.get(lid), inputs, backs)
            bounds[lid] = invariants.overflow_bounds(head, ps.signs, inputs, backs) \
                + [(n, c) for n, c in fr if "@entry" in n and "unchanged" not in n]
            shapes[lid] = [(n, c) for n, c in fr if "unchanged" in n] \
                + invariants.multisets(head, inputs, backs) + invariants.prefix_maps(head, backs, inputs)
        # Stage 1: the basic templates and the proposals. Stage 2, only if the proof fails, adds
        # families of invariants.py to what survived: the bound families (overflow bounds, entry
        # index bounds) always, the shape families (frames, permutations, prefix maps) only when
        # obligations failed. Houdini's result is monotone in the candidate set, so stage 2 finds
        # the fixpoint over its whole candidate set.
        cands = basic
        for stage in (1, 2):
            kept = _houdini(ps, D, {lid: _dedup(cs) for lid, cs in cands.items()})
            inv = {lid: _And(c for _, c in cs) for lid, cs in kept.items()}
            obls_ok, defined, reads_ok = _conclusions(m, inputs, ps, D, inv, reads0)
            extra = {lid: bounds[lid] + (shapes[lid] if complete or not obls_ok else []) for lid in kept}
            if (obls_ok and defined and reads_ok and not complete) or not any(extra.values()) or stage == 2:
                break
            cands = {lid: kept[lid] + extra[lid] for lid in kept}
        status = []
        for text, _ in proposals:
            at = [f"L{lid}" for lid in sorted(kept) if f"proposed: {text}" in [n for n, _ in kept[lid]]]
            status.append((text, f"kept at {', '.join(at)}" if at else
                           "rejected: " + ("; ".join(unevaluable[text]) if text in unevaluable and
                                           len(unevaluable[text]) == len(ps.heads) else
                                           "not inductive (or not implied at loop entry)" if ps.heads else
                                           "the function has no loop")))
        names = [n for lid in sorted(kept) for n, _ in kept[lid]]
        if len(kept) > 1:
            names = [f"L{lid}: {n}" for lid in sorted(kept) for n, _ in kept[lid]]
    except (deadline.Timeout, CUnsupported, z3.Z3Exception, KeyError, TypeError, ValueError, RuntimeError) as e:
        return SummaryResult(False, reason=f"not finished: {type(e).__name__}: {e}")
    missing = [w for w, ok in (("obligations", obls_ok), ("absence of undefined behaviour", defined),
                               ("valid memory reads", reads_ok)) if not ok]
    terminates, ranking = _termination(prog, fname, ps, D, inv, inputs, callees, callee_terminates)
    rejected = [f"{t} ({why})" for t, why in status if why.startswith("rejected")]
    reason = "" if not missing else "not provable from the invariant: " + ", ".join(missing) + (
        "; proposed invariants rejected: " + "; ".join(rejected) if rejected else "")
    return SummaryResult(not missing, obls_ok, names, reason, terminates, ranking, status)


def _conclusions(m, inputs, ps: Paths, D, inv: dict, reads0: bool):
    """(obligations, no UB, valid reads) on every path, from the invariants `inv`."""
    obls_ok, defined, reads_ok = True, True, reads0
    for cuts, pc, o in ps.ret:
        hyps = _hyps(D, pc, cuts, inv)
        gev = TermEval(inputs, None, post_mem=o.post, ret=o.value, regions=o.regions)
        gev.ev(m.gamma_ret, None)
        for t in m.gamma_post.values():
            gev.ev(t, None)
        obls = [gev.pred(ob, None) for ob in m.obligations]
        reads_ok = reads_ok and all(_valid(hyps, c) for c, _ in gev.side)
        obls_ok = obls_ok and all(_valid(hyps, ob) for ob in obls)
    for cuts, pc, _msg in ps.ub:
        if not _unsat(*_hyps(D, pc, cuts, inv)):
            defined = False
            break
    return obls_ok, defined, reads_ok


def _termination(prog, fname, ps: Paths, D, inv: dict, inputs, callees: dict, callee_terminates):
    """(terminates, ["L0: n - i", ...]): a ranking function per loop (see invariants.py)."""
    from pycparser import c_ast
    involved = {fname} | _called(prog, fname, set())
    if any(f in _called(prog, f, set()) for f in involved):
        return False, ["recursion"]
    for f in involved:
        class G(c_ast.NodeVisitor):
            found = False

            def visit_Goto(self, n):
                G.found = True
        G().visit(prog[f].body)
        if G.found:
            return False, ["goto"]
    bad = [c for c in callees if callee_terminates is None or not callee_terminates(c)]
    out, ok = [], not bad
    if bad:
        out.append(f"callee {', '.join(sorted(bad))} not proved to terminate")
    try:
        for lid in sorted(ps.heads):
            head = ps.heads[lid]
            backs = [(cuts, pc, vec) for l, cuts, pc, vec in ps.back if l == lid]
            found = None if backs else "no back edge"
            cands = invariants.ranking_candidates(head, ps.guards.get(lid, []), inputs)
            # first from the memory-free conjuncts of D ∧ pc only (a weaker hypothesis: sound, and
            # quick), then with everything including the (quantified) invariants
            t0 = time.monotonic()
            for full in (False, True):
                for text, r in (cands[:RANKING_FULL] if full else cands):
                    if found or time.monotonic() - t0 > RANKING_BUDGET_S:
                        break
                    if all(_valid_within(_hyps(D, pc, cuts, inv) if full else _scalar_part([D] + list(pc)),
                                         z3.ULT(_subst(r, head, vec), r), RANKING_TIMEOUT_MS)
                           for cuts, pc, vec in backs):
                        found = text
            out.append(f"L{lid}: {found}" if found else f"L{lid}: no ranking function found")
            ok = ok and found is not None
    except (deadline.Timeout, z3.Z3Exception) as e:
        return False, out + [f"not finished: {type(e).__name__}"]
    return ok, out


def _dedup(cands):
    seen, out = set(), []
    for name, c in cands:
        key = z3.simplify(c).sexpr()
        if key not in seen and not z3.is_true(z3.simplify(c)):
            seen.add(key)
            out.append((name, c))
    return out


def product_inputs(fn):
    from .product import unbounded_inputs
    return unbounded_inputs(fn, "s.")


def _called(prog, fname, seen) -> set:
    """Functions called (transitively) from `fname`."""
    from pycparser import c_ast

    class V(c_ast.NodeVisitor):
        def __init__(self):
            self.found = []

        def visit_FuncCall(self, n):
            if isinstance(n.name, c_ast.ID):
                self.found.append(n.name.name)
            self.generic_visit(n)
    v = V()
    v.visit(prog[fname].body)
    for c in v.found:
        if c in prog.functions and c not in seen:
            seen.add(c)
            _called(prog, c, seen)
    return seen

"""Product programs as an explicit IR: two copies of a C function, aligned at loop heads (plan M7).

A two-run obligation (check B, D-entry)

    pre(x1, x2) ∧ x1 ⇓ o1 ∧ x2 ⇓ o2   ⇒   post(o1, o2)

is proved here for every input size, for functions with any number of loops (in sequence or
nested) and calls to functions with loops (through their proved summaries). `product.py`'s
lockstep prover (one loop) is the special case "one loop, lockstep schedule".

**1. Cut paths of one copy.** Each copy is explored separately with every loop cut at its head
(`summaries.CutInterp`, here with a per-copy tag): on arrival at loop L the state vector (L's
modified locals and the writable memory) is recorded, then replaced by head symbols H_L, and
one iteration is executed. A path passes cuts c_1 … c_m (each loop at most once) and ends with
a back edge (of the loop it is iterating, after one iteration), a return, or undefined
behaviour. It splits into **segments** between control points

    entry → arrive(L)      the prefix up to the arrival at L (state: L's vector at arrival)
    L → arrive(L')         from L's head to the next loop (after leaving L, or inside L's body)
    L → back(L')           one iteration ending at the head of L' (L' = L, or an enclosing loop)
    L → ret | ub           a return / undefined behaviour from L's head (or from entry)

The **context** of a segment is the sequence of loops cut before it, ending with its source.
H_L symbols are the same on every path of a copy (one name per loop), so a context's head
symbols are shared by all segments with that context. A path condition pc covers the whole
path from the function entry (conditions on inputs and on earlier heads).

**2. The product IR.** Product control points are the diagonal pairs (P, P), P ∈ {entry} ∪
loops: "loop L of copy 1 is aligned with loop L of copy 2". For a context C ending at P and
each pair (s1, s2) of segments of copy 1 and copy 2 with context C, the product has one edge:

    s1, s2 both back(P), schedule guard g:
        both   (σ1, σ2) → (T1 σ1, T2 σ2)  under ¬cL ∧ ¬cR
        left   (σ1, σ2) → (T1 σ1, σ2)     under cL           (copy 1 iterates alone)
        right  (σ1, σ2) → (σ1, T2 σ2)     under ¬cL ∧ cR
    s1 back(P), s2 not:  left  (copy 2 waits: it is about to leave P, or to return from P)
    s2 back(P), s1 not:  right
    otherwise, same destination Q (arrive(Q), back(Q) for an enclosing Q, or ret):
        both → (Q, Q), resp. exit → (ret, ret)
    otherwise:           misaligned (the copies leave P towards different points)
    one of them ub:      skipped (the obligation is about defined executions; check A owns UB)
    one of them is the failure of a summarized callee's precondition: abort

The schedule (cL, cR) per loop is a pair of formulas over the two heads: lockstep is
cL = cR = false; "catch-up on v" is cL = v1 < v2, cR = v2 < v1 (step the copy that is behind).

**3. VCs.** With Inv_L(H_L¹, H_L²) the relational invariant of loop L, and for an edge with
context C = (L_1 … L_m) the hypotheses

    Hyp(s1, s2) = pre ∧ base1 ∧ base2 ∧ pc(s1) ∧ pc(s2) ∧ ⋀_j Inv_{L_j}(H_{L_j}¹, H_{L_j}²)

the prover checks (each as one unsatisfiability query, z3, with spec lemma instances)

    initiation   both arrive(Q):   Hyp ∧ g ⇒ Inv_Q(state1, state2)
    consecution  both/left/right:  Hyp ∧ g ⇒ Inv_P(T1 σ1 | σ1, T2 σ2 | σ2)  (g = the schedule guard)
                 both back(Q), Q enclosing P:  Hyp ⇒ Inv_Q(state1, state2)
    exit         both ret:         Hyp ⇒ post(o1, o2)
    alignment    misaligned:       Hyp ⇒ false
                 abort:            Hyp ⇒ false

Invariants are found in two phases. (a) **Unary**: per copy c, Houdini over single-copy
templates with the VCs  base_c ∧ pc(s) ∧ U^c_ctx ⇒ U^c_Q(state)  for every segment s arriving
at or returning to Q (exactly `summaries.py`'s cut invariants); U¹ ∧ U² are then added to Hyp
for the loops of the context (they hold at every head visit of every execution, so in every
product state). (b) **Relational**: Houdini over relational templates with the product VCs
above (drop the candidates some initiation/consecution VC refutes, until stable). Exit and
alignment VCs are checked with the result. Any VC that fails (or is undecided) makes the
proof fail: the verdict stays unknown (bounded), never verified.

Before (b), the **sequential** composition is tried (copy 1 runs to its end, then copy 2, no
alignment at all): for every ret segment s1 of copy 1 and s2 of copy 2, of any contexts,

    pre ∧ base1 ∧ base2 ∧ pc(s1) ∧ pc(s2) ∧ U¹_ctx(s1) ∧ U²_ctx(s2) ⇒ post(o1, o2)

plus  pre ∧ base_c ∧ pc(s) ∧ U^c_ctx ⇒ false  for every pre-ub segment. Every terminating
execution ends with some ret segment whose condition holds (heads = last visits, where U
holds), so this covers every pair of executions. It settles D-entry (pre = true) whenever
the copies' own facts (frames, bounds) suffice, for any loop structure.

**4. Why this is sound (coverage).** Take any two terminating, defined executions with
pre(x1, x2). Run the product: at (P, P) each copy's next segment is determined by its state
(the copies are deterministic; cut paths partition the executions), and the edge for that pair
is taken; its guard selects one of both / left / right, and each of them advances at least one
copy along its own execution, which it may since a copy only waits when the other one moves.
Every step consumes a segment of a finite execution, so the product run ends, and it can only
end at (ret, ret) or at a misaligned / abort edge, which the alignment VCs exclude. Along the
run, each pair of head states (σ1, σ2) at (L, L) satisfies Inv_L, by induction over the run
with initiation and consecution: the hypotheses of an edge only assume Inv at the context's
loops, and the heads of a context are exactly the last product state at that loop (for an
enclosing loop: the state at the start of the current iteration of both copies; for an
earlier loop in sequence: the final heads, which the product reaches since it leaves a loop
only when both copies leave it). Hence the exit VC applies to (o1, o2). Pairs of segments with
different contexts are never paired: the product reaches them only through a misaligned edge.
Undefined behaviour ends an execution that the obligation does not quantify over (as in the
bounded checks, which only pair `ret` paths; check A reports UB). A failing precondition of a
summarized callee is not UB of the source, so it must be excluded (abort VC): U and Inv are
justified up to the first such step, and the abort VC shows that this step never comes.

Calls to functions with loops use the callee's proved summary (as in `summaries.py`) and, in
addition, **determinism**: the result and the written memory are the same uninterpreted
functions of (arguments, memory, region sizes) in both copies, so equal calls give equal
results. A C function of the supported subset is deterministic, so this is sound.

Assumed, as for the single-run summaries: both runs terminate (partial correctness) and
pointer parameters address disjoint regions.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import z3
from pycparser import c_generator

from . import deadline, spec
from .cfront import CInputs, CUnsupported, UBSignal, region_size
from .engine import Infeasible, Outcome, explore
from .summaries import CutInterp, _BackEdge, _candidates as _unary_templates, _dedup, _guard_bounds
from .values import IntV, OpaqueV, PtrV, StructV

SOLVER_TIMEOUT_MS = 10000
HOUDINI_TIMEOUT_MS = 2000     # one candidate at one edge: undecided = dropped
DEBUG = False
NO_MBQI = False
SUB = {1: "₁", 2: "₂"}


# ------------------------------------------------------------- one copy, cut


@dataclass
class Segment:
    """A piece of one copy's cut path between two control points (see the module docstring)."""
    copy: int
    idx: int
    ctx: tuple                 # loop ids of the cuts passed; the last one is the source (empty: entry)
    kind: str                  # enter | back | ret | ub | pre-ub
    dst: object                # loop id (enter, back) or None
    pc: list
    state: list | None = None  # [(key, term)] at the destination (arrival state, state after the iteration)
    outcome: Outcome | None = None
    msg: str = ""

    @property
    def src(self):
        return self.ctx[-1] if self.ctx else None

    def target(self) -> str:
        return {"enter": f"arrive(L{self.dst})", "back": f"back(L{self.dst})",
                "ret": "ret", "ub": "ub", "pre-ub": "ub(callee precondition)"}[self.kind]


@dataclass
class CopyCut:
    copy: int
    inputs: CInputs
    segments: list = field(default_factory=list)
    heads: dict = field(default_factory=dict)        # loop id -> [(key, head symbol)]
    guards: dict = field(default_factory=dict)       # loop id -> [(text, IntV)]
    first_entry: dict = field(default_factory=dict)  # loop id -> arrival state when the same on every path


class ProductCutInterp(CutInterp):
    """`summaries.CutInterp` with deterministic summarized calls (equal calls, equal results)."""

    def _summarized_call(self, name, args):
        fn = self.prog[name]
        mem0 = dict(self.mem)
        actual = [self.coerce(a, t) for (_, t), a in zip(fn.params, args)]
        ret = super()._summarized_call(name, args)
        key, sig = [], [name]
        for a in actual:
            flat = _flat(a)
            if flat is None:
                return ret                     # e.g. a callback argument: no determinism constraint
            key += flat
            if isinstance(a, PtrV):
                sig.append(f"*{a.region}")
        for k in sorted(mem0):
            key.append(mem0[k])
            sig.append(k)
            if k in self.regions:
                key.append(region_size(self.regions, k))
        tag = "det!" + "|".join(sig)
        sorts = [t.sort() for t in key]
        eqs = []
        for i, leaf in enumerate(_flat(ret) or []):
            eqs.append(leaf == z3.Function(f"{tag}!ret{i}", *sorts, leaf.sort())(*key))
        for k in sorted(self.mem):
            if k in mem0 and not self.mem[k].eq(mem0[k]):
                eqs.append(self.mem[k] == z3.Function(f"{tag}!post!{k}", *sorts, self.mem[k].sort())(*key))
        if eqs and not self.ctx.branch(z3.And(eqs)):
            raise Infeasible()
        return ret


def _flat(v):
    if isinstance(v, IntV):
        return [v.term]
    if isinstance(v, PtrV):
        return [v.off, z3.If(v.null, z3.BitVecVal(1, 1), z3.BitVecVal(0, 1))] if v.region is not None else None
    if isinstance(v, OpaqueV):
        return [v.term]
    if isinstance(v, StructV):
        out = []
        for f in sorted(v.fields):
            x = _flat(v.fields[f])
            if x is None:
                return None
            out += x
        return out
    if type(v).__name__ == "UnitV":
        return []
    return None


def cut_copy(prog, fname: str, inputs: CInputs, base, copy: int, loop_cap: int = 8,
             callees: dict | None = None) -> CopyCut:
    """Explore one copy with every loop of `fname` cut at its head; split its paths into segments."""
    from .product import _assigned, _loops
    loops = {}
    for i, lp in enumerate(_loops(prog[fname].body)):
        loops[id(lp.stmt)] = (i, _assigned(lp.stmt) | _assigned(lp.cond) | _assigned(getattr(lp, "next", None)))
    tag = f"c{copy}."

    def run(ctx):
        it = ProductCutInterp(prog, ctx, inputs.mem, inputs.regions, tag, loops, callees or {})
        try:
            v = it.call(fname, [inputs.args[n] for n, _ in inputs.fn.params])
            out = Outcome("ret", v, post=it.mem)
        except _BackEdge:
            out = Outcome("back")
        except UBSignal as e:
            out = Outcome("ub", post=it.mem, msg=str(e))
        out.cuts, out.end = it.cuts, it.end
        return out

    cc = CopyCut(copy, inputs)
    seen, entries = set(), {}

    def add(seg):
        k = (seg.ctx, seg.kind, seg.dst, tuple(str(c) for c in seg.pc),
             tuple(str(t) for _, t in seg.state or []), seg.msg)
        if k not in seen:
            seen.add(k)
            seg.idx = len(cc.segments)
            cc.segments.append(seg)

    for p in explore(run, [base], loop_cap=loop_cap, merge=False):
        o = p.outcome
        if o.kind == "bound":
            raise CUnsupported("a loop outside the cut ones exceeded the bound")
        ctx = ()
        for c in o.cuts:
            lid = c["loop"]
            if lid not in cc.heads:
                cc.heads[lid] = c["head"]
            elif [k for k, _ in cc.heads[lid]] != [k for k, _ in c["head"]]:
                raise CUnsupported("loop-head state differs between paths")
            cc.guards.setdefault(lid, c["guard"])
            entries.setdefault(lid, []).append(c["entry"])
            add(Segment(copy, 0, ctx, "enter", lid, p.pc[:c["k"]], c["entry"]))
            ctx = ctx + (lid,)
        if o.kind == "back":
            add(Segment(copy, 0, ctx, "back", o.end[1], p.pc, o.end[2]))
        elif o.kind == "ret":
            add(Segment(copy, 0, ctx, "ret", None, p.pc, outcome=o))
        elif o.kind == "ub":
            kind = "pre-ub" if o.msg.startswith("the precondition of") else "ub"
            add(Segment(copy, 0, ctx, kind, None, p.pc, msg=o.msg))
    for lid, vecs in entries.items():
        if all(all(a.eq(b) for (_, a), (_, b) in zip(vecs[0], v)) for v in vecs[1:]):
            cc.first_entry[lid] = vecs[0]
    return cc


# ------------------------------------------------------------- the product IR


@dataclass
class Schedule:
    """Which copy moves when both are about to iterate loop L (cL: copy 1 alone, cR: copy 2 alone)."""
    name: str = "lockstep"
    var: str = ""              # catch-up variable (head key), "" for lockstep

    def guards(self, h1, h2):
        if not self.var:
            return z3.BoolVal(False), z3.BoolVal(False)
        a, b = dict(h1)[self.var], dict(h2)[self.var]
        return z3.ULT(a, b), z3.ULT(b, a)


@dataclass
class Edge:
    kind: str                  # both | left | right | exit | misaligned | abort
    ctx: tuple                 # the product point (context) the edge leaves
    s1: Segment
    s2: Segment
    sched: str = ""            # "" | "both" | "left" | "right": the schedule case for two back edges of P

    @property
    def target(self):
        """Loop whose invariant the edge must establish, or None (exit / alignment VC)."""
        if self.kind in ("left", "right"):
            return self.ctx[-1]
        if self.kind == "both":
            return self.s1.dst
        return None


@dataclass
class Product:
    fname: str
    c1: CopyCut
    c2: CopyCut
    loops: dict                # loop id -> header text
    schedules: dict            # loop id -> Schedule
    edges: list

    def points(self) -> list:
        return sorted({e.ctx for e in self.edges}, key=lambda c: (len(c), c))


def build(c1: CopyCut, c2: CopyCut, fname: str, loop_text: dict, schedules: dict) -> Product:
    """The product edges for every pair of segments with the same context (module docstring §2)."""
    for lid in set(c1.heads) & set(c2.heads):
        if [k for k, _ in c1.heads[lid]] != [k for k, _ in c2.heads[lid]]:
            raise CUnsupported(f"loop L{lid}: the copies' head states differ")
    by_ctx = {}
    for s in c2.segments:
        by_ctx.setdefault(s.ctx, []).append(s)
    edges = []
    for s1 in c1.segments:
        for s2 in by_ctx.get(s1.ctx, []):
            P = s1.src
            if "ub" in (s1.kind, s2.kind):
                continue
            if "pre-ub" in (s1.kind, s2.kind):
                edges.append(Edge("abort", s1.ctx, s1, s2))
                continue
            b1 = s1.kind == "back" and s1.dst == P
            b2 = s2.kind == "back" and s2.dst == P
            if b1 and b2:
                sch = schedules.get(P, Schedule())
                edges.append(Edge("both", s1.ctx, s1, s2, "both"))
                if sch.var:
                    edges.append(Edge("left", s1.ctx, s1, s2, "left"))
                    edges.append(Edge("right", s1.ctx, s1, s2, "right"))
            elif b1:
                edges.append(Edge("left", s1.ctx, s1, s2))
            elif b2:
                edges.append(Edge("right", s1.ctx, s1, s2))
            elif (s1.kind, s1.dst) == (s2.kind, s2.dst) and s1.kind in ("enter", "back"):
                edges.append(Edge("both", s1.ctx, s1, s2))
            elif s1.kind == s2.kind == "ret":
                edges.append(Edge("exit", s1.ctx, s1, s2))
            else:
                edges.append(Edge("misaligned", s1.ctx, s1, s2))
    return Product(fname, c1, c2, loop_text, schedules, edges)


def _point(ctx) -> str:
    return "entry" if not ctx else "/".join(f"L{l}" for l in ctx)


def _seg_name(s: Segment) -> str:
    return f"{SUB[s.copy]}#{s.idx}"


def _edge_dst(e: Edge) -> str:
    if e.kind in ("left", "right"):
        return f"L{e.ctx[-1]}"
    if e.kind == "both":
        return f"L{e.s1.dst}"
    return {"exit": "ret", "misaligned": "⊥", "abort": "⊥"}[e.kind]


def _cond(pc) -> str:
    f = z3.simplify(z3.And(pc)) if pc else z3.BoolVal(True)
    return " ".join(str(f).split())


def print_product(p: Product, conditions: bool = True) -> str:
    """A stable textual form of the product (points, schedules, edges, and each copy's segments)."""
    out = [f"product {p.fname}"]
    for lid in sorted(p.loops):
        keys = ", ".join(k for k, _ in p.c1.heads.get(lid, []))
        sch = p.schedules.get(lid, Schedule())
        out.append(f"  loop L{lid}: {p.loops[lid]}  head [{keys}]  schedule {sch.name}")
    for ctx in p.points():
        out.append(f"  point ({_point(ctx)}, {_point(ctx)})")
        for e in [e for e in p.edges if e.ctx == ctx]:
            g = f" if {e.sched} guard" if e.sched and p.schedules.get(e.ctx[-1], Schedule()).var else ""
            out.append(f"    {e.kind:<10} {_seg_name(e.s1)} {_seg_name(e.s2)} -> {_edge_dst(e)}{g}")
    for c in (p.c1, p.c2):
        out.append(f"  copy {SUB[c.copy]}")
        for s in c.segments:
            line = f"    {_seg_name(s)} {_point(s.ctx)} -> {s.target()}"
            if conditions:
                line += f"  when {_cond(s.pc)}"
            out.append(line)
    return "\n".join(out)


# ------------------------------------------------------------- candidates


def _rel_candidates(h1, h2, in1: CInputs, in2: CInputs, fe1, fe2) -> list:
    """Relational templates over the two heads of one loop."""
    out = []
    k = z3.BitVec("pinv!k", 64)
    d1, d2 = dict(h1), dict(h2)
    for (key, a), (_, b) in zip(h1, h2):
        if a.sort() == b.sort():
            out.append((f"{key}₁ = {key}₂", a == b))
    params = [(n, v) for n, v in in1.args.items() if isinstance(v, IntV) and v.term.size() == 64]
    idx = [(key, t) for key, t in h1 if not key.startswith("mem:") and z3.is_bv(t) and t.size() == 64]
    for key, a in h1:
        if not key.startswith("mem:") or not z3.is_array(a) or a.domain() != z3.BitVecSort(64):
            continue
        b = d2[key]
        r = key[4:]
        bounds = [(pn, pv.term) for pn, pv in params]
        if r in in1.regions:
            bounds.append((f"size({r})", in1.regions[r].size))
        bounds += [(ki, ti) for ki, ti in idx]
        for bn, bt in bounds:
            out.append((f"{r}₁[0:{bn}₁] = {r}₂[0:{bn}₁]",
                        z3.ForAll([k], z3.Implies(z3.ULT(k, bt), a[k] == b[k]))))
    if fe1 and fe2:
        e1, e2 = dict(fe1), dict(fe2)
        for key, a in h1:
            if key.startswith("mem:") or not z3.is_bv(a) or key not in e1 or key not in e2:
                continue
            off = z3.simplify(e1[key] - e2[key])
            if not z3.is_bv_value(off) or off.as_long() != 0:
                out.append((f"{key}₁ - {key}₂ = {key}₁@entry - {key}₂@entry", a - d2[key] == e1[key] - e2[key]))
    return out


def _same_copy_differences(head, first_entry, sub) -> list:
    """v - w = (v - w)@entry for two loop-modified integers of one copy (e.g. c = i + k)."""
    if not first_entry:
        return []
    at = dict(first_entry)
    ints = [(k, t) for k, t in head if not k.startswith("mem:") and z3.is_bv(t) and k in at]
    out = []
    for i, (ka, ta) in enumerate(ints):
        for kb, tb in ints[i + 1:]:
            if ta.size() == tb.size():
                out.append((f"{ka}{sub} - {kb}{sub} = ({ka} - {kb})@entry", ta - tb == at[ka] - at[kb]))
    return out


def _catchup_candidates(h1, h2, var, fe1, fe2) -> list:
    """Templates for the schedule "catch-up on v": the copy that is ahead waits (its state is
    still the entry state while the other one is behind), and the copies agree once v₁ = v₂."""
    d1, d2 = dict(h1), dict(h2)
    a, b = d1[var], d2[var]
    out = [(f"{var}₁ <= {var}₂", z3.ULE(a, b)), (f"{var}₂ <= {var}₁", z3.ULE(b, a))]
    for (key, x), (_, y) in zip(h1, h2):
        if key != var and x.sort() == y.sort():
            out.append((f"{var}₁ = {var}₂ ⇒ {key}₁ = {key}₂", z3.Implies(a == b, x == y)))
    for behind, ahead, lt in (("₁", "₂", z3.ULT(a, b)), ("₂", "₁", z3.ULT(b, a))):
        for sub, h, fe in (("₁", h1, fe1), ("₂", h2, fe2)):
            at = dict(fe or [])
            for key, x in h:
                if key in at and not key.startswith("mem:"):
                    out.append((f"{var}{behind} < {var}{ahead} ⇒ {key}{sub} = {key}{sub}@entry",
                                z3.Implies(lt, x == at[key])))
    return out


def _param_frames(head, inputs, sub) -> list:
    """w[p:] unchanged for a written region w and a 64-bit integer parameter p (the frame of a
    loop that writes w only below p)."""
    k = z3.BitVec("pinv!f", 64)
    out = []
    for key, t in head:
        r = key[4:]
        if not key.startswith("mem:") or r not in inputs.mem or inputs.mem[r].sort() != t.sort():
            continue
        for pn, pv in inputs.args.items():
            if isinstance(pv, IntV) and pv.term.size() == 64:
                out.append((f"{r}[{pn}:] unchanged [{sub}]",
                            z3.ForAll([k], z3.Implies(z3.ULE(pv.term, k), t[k] == inputs.mem[r][k]))))
    return out


def unary_candidates(c: CopyCut, lid) -> list:
    """Templates over one copy's head (`summaries.py`'s, without the prefix sums: functional facts
    are the summary route's job and only slow down these queries), plus parameter frames and
    constant differences of two loop-modified integers."""
    h, fe, sub = c.heads[lid], c.first_entry.get(lid), SUB[c.copy]
    un = [(n, f) for n, f in _unary_templates(h, c.inputs) + _guard_bounds(h, c.guards.get(lid, []))
          if "Sum(" not in n]
    return _dedup([(f"{n} [{sub}]", f) for n, f in un] + _param_frames(h, c.inputs, sub)
                  + _same_copy_differences(h, fe, sub))


def candidates(p: Product, lid) -> list:
    """Relational templates for loop `lid` (plus the catch-up templates of its schedule)."""
    c1, c2 = p.c1, p.c2
    h1, h2 = c1.heads[lid], c2.heads[lid]
    fe1, fe2 = c1.first_entry.get(lid), c2.first_entry.get(lid)
    out = _rel_candidates(h1, h2, c1.inputs, c2.inputs, fe1, fe2)
    sch = p.schedules.get(lid, Schedule())
    if sch.var:
        out += _catchup_candidates(h1, h2, sch.var, fe1, fe2)
    return _dedup(out)


# ------------------------------------------------------------- the prover


@dataclass
class ProductResult:
    proved: bool
    reason: str = ""
    invariant: list = field(default_factory=list)
    alignment: str = ""
    product: Product | None = None


def _check(hyps, goal, cap_ms: int = None):
    """("valid" | "sat" | "unknown", model or None) for  hyps ⇒ goal, with spec lemma instances."""
    deadline.check()
    fs = list(hyps) + [z3.Not(goal)]
    s = z3.Solver()
    s.set("timeout", deadline.ms_left(cap_ms or SOLVER_TIMEOUT_MS))
    if NO_MBQI:
        s.set("smt.mbqi", False)
    s.add(*fs, *spec.instances(fs))
    r = s.check()
    if r == z3.unsat:
        return "valid", None
    return ("sat", s.model()) if r == z3.sat else ("unknown", None)


def _valid(hyps, goal, cap_ms: int = None) -> str:
    return _check(hyps, goal, cap_ms)[0]


def _And(cs):
    cs = list(cs)
    return z3.And(cs) if cs else z3.BoolVal(True)


def _subst(term, head, vec):
    return z3.substitute(term, *[(h, v) for (_, h), (_, v) in zip(head, vec) if not h.eq(v)])


@dataclass
class VC:
    """One initiation / consecution condition: hyps(inv) ⇒ goal(Inv_target)."""
    target: object
    ctx: tuple
    hyps: object        # inv: {loop: formula} -> [formula]
    goal: object        # formula over the target's heads -> formula at the edge's end
    label: object = None


def houdini(vcs: list, cands: dict, dropped: dict | None = None) -> dict:
    """Drop the candidates refuted at some VC, until stable (worklist: weakening Inv_T only
    weakens the hypotheses of VCs whose context contains T). A failing conjunction's
    counterexample drops every candidate it falsifies at once; candidates it cannot evaluate
    are checked one by one. An undecided query counts as a refutation (drop), never as a proof."""
    kept = {l: list(cs) for l, cs in cands.items()}
    todo = list(range(len(vcs)))
    queued = set(todo)
    while todo:
        i = todo.pop(0)
        queued.discard(i)
        vc = vcs[i]
        cs = kept.get(vc.target, [])
        if not cs:
            continue
        inv = {l: _And(c for _, c in xs) for l, xs in kept.items()}
        h = vc.hyps(inv)
        survivors = list(cs)
        while survivors:
            r, mdl = _check(h, vc.goal(_And(c for _, c in survivors)), HOUDINI_TIMEOUT_MS)
            if r == "valid":
                break
            drop, undecided = set(), []
            if mdl is not None:
                for j, (_, c) in enumerate(survivors):
                    v = mdl.eval(vc.goal(c), model_completion=True)
                    if z3.is_false(v):
                        drop.add(j)
                    elif not z3.is_true(v):
                        undecided.append(j)
            if not drop:   # the model falsifies none it can evaluate: check the others one by one
                rest = undecided if undecided else range(len(survivors))
                drop = {j for j in rest if _valid(h, vc.goal(survivors[j][1]), HOUDINI_TIMEOUT_MS) != "valid"}
                if not drop and undecided:
                    drop = {j for j in range(len(survivors)) if j not in undecided and
                            _valid(h, vc.goal(survivors[j][1]), HOUDINI_TIMEOUT_MS) != "valid"}
                if not drop:
                    break      # each candidate holds on its own (so does the conjunction): keep
            survivors = [x for j, x in enumerate(survivors) if j not in drop]
        if len(survivors) != len(cs):
            gone = [n for n, _ in cs if all(n != m for m, _ in survivors)]
            if DEBUG:
                print("houdini:", vc.label, "drops", gone)
            if dropped is not None:
                for n in gone:
                    dropped.setdefault((vc.target, n), vc.label)
            kept[vc.target] = survivors
            for j, other in enumerate(vcs):
                if vc.target in other.ctx and j not in queued:
                    todo.append(j)
                    queued.add(j)
    return kept


def unary_invariants(c: CopyCut, base) -> dict:
    """Single-copy cut invariants of copy c (as in `summaries.py`): for every segment that
    arrives at or returns to the head of Q,  base ∧ pc ∧ U_ctx ⇒ U_Q(state). They hold at
    every visit of Q's head of every execution of the copy, hence in every product state."""
    vcs = []
    for s in c.segments:
        if s.kind in ("enter", "back"):
            vcs.append(VC(s.dst, s.ctx, lambda inv, s=s: [base, _And(s.pc)] + [inv[l] for l in s.ctx if l in inv],
                          lambda f, s=s: _subst(f, c.heads[s.dst], s.state), _seg_name(s)))
    return houdini(vcs, {l: unary_candidates(c, l) for l in c.heads})


class _Prover:
    def __init__(self, p: Product, pre, post, unary: dict):
        self.p, self.pre, self.post = p, pre, post
        self.unary = unary          # loop -> proved unary invariants of both copies (a formula)
        self.dropped = {}           # (loop, candidate name) -> the edge that refuted it first

    def hyps(self, e: Edge, inv: dict):
        hs = [self.pre, _And(e.s1.pc), _And(e.s2.pc)] + [inv[l] for l in e.ctx if l in inv] \
            + [self.unary[l] for l in e.ctx if l in self.unary]
        if e.sched:
            P = e.ctx[-1]
            cl, cr = self.p.schedules.get(P, Schedule()).guards(self.p.c1.heads[P], self.p.c2.heads[P])
            hs.append({"both": z3.And(z3.Not(cl), z3.Not(cr)), "left": cl,
                       "right": z3.And(z3.Not(cl), cr)}[e.sched])
        return hs

    def goal(self, e: Edge, f):
        """Instantiate the target invariant formula `f` (over the target loop's heads) at the edge's end."""
        c1, c2 = self.p.c1, self.p.c2
        if e.kind == "left":
            return _subst(f, c1.heads[e.target], e.s1.state)
        if e.kind == "right":
            return _subst(f, c2.heads[e.target], e.s2.state)
        return _subst(_subst(f, c1.heads[e.target], e.s1.state), c2.heads[e.target], e.s2.state)

    def run(self, unary_names: list) -> ProductResult:
        p = self.p
        cands = {l: candidates(p, l) for l in sorted(set(p.c1.heads) & set(p.c2.heads))}
        vcs = [VC(e.target, e.ctx, lambda inv, e=e: self.hyps(e, inv), lambda f, e=e: self.goal(e, f), e)
               for e in p.edges if e.target is not None]
        kept = houdini(vcs, cands, self.dropped)
        inv = {l: _And(c for _, c in cs) for l, cs in kept.items()}
        names = [f"L{l}: {n}" for l in sorted(kept) for n, _ in kept[l]] + unary_names
        align = alignment_text(p)
        for e in p.edges:
            if e.kind == "exit":
                r = _valid(self.hyps(e, inv), self.post(e.s1.outcome, e.s2.outcome))
                if r != "valid":
                    return ProductResult(False, f"postcondition not provable from the invariant ({r}) "
                                         f"on {_seg_name(e.s1)} {_seg_name(e.s2)}", names, align, p)
            elif e.kind in ("misaligned", "abort"):
                r = _valid(self.hyps(e, inv), z3.BoolVal(False))
                if r != "valid":
                    what = ("the copies leave " + _point(e.ctx) + " towards different points ("
                            + e.s1.target() + " / " + e.s2.target() + ")") if e.kind == "misaligned" else \
                        "a summarized callee's precondition may fail"
                    return ProductResult(False, f"alignment not provable: {what} ({r})", names, align, p)
        return ProductResult(True, "proved with a relational invariant", names, align, p)


def sequential(c1: CopyCut, c2: CopyCut, pre, post, u1: dict, u2: dict, fname, texts, names) -> ProductResult:
    """Self-composition without alignment: for every ret segment s1 of copy 1 and s2 of copy 2
    (any contexts),  pre ∧ pc(s1) ∧ pc(s2) ∧ U¹_ctx(s1) ∧ U²_ctx(s2) ⇒ post(o1, o2), where U are the
    proved unary invariants. Coverage: every terminating execution ends in a ret segment, with
    its heads at the last visits, where U holds; so it also needs every summarized-callee
    precondition failure (pre-ub) to be infeasible:  base ∧ pc ∧ U_ctx ⇒ false."""
    inv1 = {l: _And(c for _, c in cs) for l, cs in u1.items()}
    inv2 = {l: _And(c for _, c in cs) for l, cs in u2.items()}
    p = Product(fname, c1, c2, texts, {}, [])
    align = "sequential (copy 1 runs to its end, then copy 2; unary invariants only)"
    hyp = lambda s, inv: [_And(s.pc)] + [inv[l] for l in s.ctx if l in inv]
    for c, inv in ((c1, inv1), (c2, inv2)):
        for s in c.segments:
            if s.kind == "pre-ub" and _valid([pre] + hyp(s, inv), z3.BoolVal(False)) != "valid":
                return ProductResult(False, "sequential: a summarized callee's precondition may fail", names, align, p)
    for s1 in c1.segments:
        if s1.kind != "ret":
            continue
        for s2 in c2.segments:
            if s2.kind != "ret":
                continue
            r = _valid([pre] + hyp(s1, inv1) + hyp(s2, inv2), post(s1.outcome, s2.outcome), HOUDINI_TIMEOUT_MS)
            if r != "valid":
                return ProductResult(False, f"sequential: postcondition not provable ({r})", names, align, p)
    return ProductResult(True, "proved from the copies' own invariants", names, align, p)


def alignment_text(p: Product) -> str:
    parts = []
    for lid in sorted(p.loops):
        sch = p.schedules.get(lid, Schedule())
        alone = any(e.kind in ("left", "right") and not e.sched and e.ctx and e.ctx[-1] == lid for e in p.edges)
        parts.append(f"L{lid} {sch.name}" + (", a copy iterates alone while the other waits to leave" if alone else ""))
    return "; ".join(parts) if parts else "loop-free"


def _loop_texts(prog, fname) -> dict:
    from .product import _loops
    gen = c_generator.CGenerator()
    out = {}
    for i, lp in enumerate(_loops(prog[fname].body)):
        kw = type(lp).__name__.lower().replace("dowhile", "do-while")
        out[i] = f"{kw} ({gen.visit(lp.cond) if lp.cond is not None else ''})"
    return out


def build_product(prog, fname, in1, in2, base1, base2, loop_cap=8, callees=None, schedules=None) -> Product:
    c1 = cut_copy(prog, fname, in1, base1, 1, loop_cap, callees)
    c2 = cut_copy(prog, fname, in2, base2, 2, loop_cap, callees)
    return build(c1, c2, fname, _loop_texts(prog, fname), schedules or {})


def prove(prog, fname: str, in1: CInputs, in2: CInputs, pre, post, base1, base2, loop_cap: int = 8,
          callees: dict | None = None, max_schedules: int = 3) -> ProductResult:
    """Prove  pre(in1, in2) ∧ run1 ∧ run2 ⇒ post(o1, o2)  for all input sizes (module docstring).

    Tries the lockstep schedule first, then "catch-up" schedules on loop-modified integers
    (at most `max_schedules`), each with its own Houdini run. `callees`: name -> contract with
    a proved summary, for calls to functions with loops."""
    pre = z3.And(pre, base1, base2)
    c1 = cut_copy(prog, fname, in1, base1, 1, loop_cap, callees)
    c2 = cut_copy(prog, fname, in2, base2, 2, loop_cap, callees)
    texts = _loop_texts(prog, fname)
    # phase 1: unary invariants of each copy alone (cheap queries), then fixed hypotheses
    u1, u2 = unary_invariants(c1, base1), unary_invariants(c2, base2)
    unary = {l: _And([c for _, c in u1.get(l, [])] + [c for _, c in u2.get(l, [])]) for l in set(u1) | set(u2)}
    unary_names = [f"L{l}: {n}" for u in (u1, u2) for l in sorted(u) for n, _ in u[l]]
    # phase 2: sequential composition (copy 1 runs to its end, then copy 2): no alignment, the
    # unary invariants only; enough when pre and the copies' own facts imply post
    r = sequential(c1, c2, pre, post, u1, u2, fname, texts, unary_names)
    if r.proved:
        return r
    # phase 3: relational Houdini over the aligned product, lockstep first
    p = build(c1, c2, fname, texts, {l: Schedule() for l in texts})
    lock = _Prover(p, pre, post, unary)
    r = lock.run(unary_names)
    if r.proved:
        return r
    # catch-up schedules: only for loops where both copies may iterate together
    looping = sorted({e.ctx[-1] for e in p.edges if e.sched == "both"})
    vars_ = []
    for l in looping:      # catch up on v only where the copies may arrive with v₁ ≠ v₂
        for k, t in c1.heads[l]:
            e = lock.dropped.get((l, f"{k}₁ = {k}₂"))
            if not k.startswith("mem:") and z3.is_bv(t) and k not in vars_ \
                    and e is not None and e.kind == "both" and e.s1.kind == "enter":
                vars_.append(k)
    first = r
    for v in vars_[:max_schedules]:
        sch = {l: (Schedule(f"catch-up on {v}", v) if any(k == v for k, _ in c1.heads[l]) else Schedule())
               for l in texts}
        r = _Prover(build(c1, c2, fname, texts, sch), pre, post, unary).run(unary_names)
        if r.proved:
            return r
    return first

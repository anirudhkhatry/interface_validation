"""Unbounded proofs of two-run checks with product programs and relational invariants.

The bounded checks (`checks.py`) decide a two-run obligation

    pre(x1, x2)  ∧  run1  ∧  run2   ⇒   post(out1, out2)

by enumerating both runs' paths with loops unrolled to N+2 and arrays capped at N. Passing
is then only "no counterexample within N". This module proves the same obligation for
every input size, for functions with one (non-nested) loop:

* **Product program, lockstep.** Both copies run the same C code. Each copy's loop is cut
  at its head (`HavocInterp`): the loop-modified locals and writable memory are replaced
  by fresh symbols (the head state H), the condition is taken once, and one iteration is
  executed (a back edge H → H'), or the loop is left and the rest of the function runs.
  This yields, per copy: entry paths (inputs → H at loop entry), back paths (H → H'),
  exit paths (H → result) and early paths (inputs → result, no loop).
* **Relational invariant (Houdini).** Candidates relate the two copies' head states
  (`H1[j] = H2[j]`) and each head state to the inputs (memory or a parameter unchanged).
  Candidates that fail at loop entry are dropped, then candidates not preserved by one
  lockstep iteration are dropped until a fixpoint. What remains is an inductive invariant.
* **Obligations.** With the invariant: the copies cannot leave the loop in different
  iterations (alignment); every pair of exit paths satisfies `post`; every pair of early
  paths satisfies `post`; an early path cannot pair with a looping one.

`product_ir.py` (plan M7) generalizes this to an explicit product IR: any number of loops,
asynchronous steps at loop heads, sequential composition, callees with loops; `checks._try_prove`
tries it first and keeps this prover as the fallback for single loops.

All queries go to a plain z3 solver (bit-vectors, arrays, quantifiers). A proof is sound for
every input size; failing to prove means "unknown" (the bounded verdict stands), never a
counterexample. The precondition only mentions inputs, which do not change during a run,
so it is assumed in every query rather than inferred.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import z3
from pycparser import c_ast

from . import deadline
from .cfront import (CInputs, CInterp, CUnsupported, UBSignal, _Break, _Continue, make_c_inputs)
from .engine import BoundExceeded, Outcome, explore
from .values import IntV, PtrV, StructV


class _BackEdge(Exception):
    pass


# ------------------------------------------------------------------ the loop to cut


def _loops(node) -> list:
    out = []

    class V(c_ast.NodeVisitor):
        def visit_For(self, n):
            out.append(n)
            self.generic_visit(n)
        visit_While = visit_DoWhile = visit_For
    V().visit(node)
    return out


def _assigned(node) -> set:
    """Identifiers a statement may assign (=, op=, ++/--), including struct fields of them."""
    names = set()

    def base(e):
        while isinstance(e, (c_ast.StructRef, c_ast.ArrayRef)):
            e = e.name
        return e.name if isinstance(e, c_ast.ID) else None

    class V(c_ast.NodeVisitor):
        def visit_Assignment(self, n):
            if isinstance(n.lvalue, (c_ast.ID, c_ast.StructRef)) and not (
                    isinstance(n.lvalue, c_ast.StructRef) and n.lvalue.type == "->"):
                b = base(n.lvalue)
                if b:
                    names.add(b)
            self.generic_visit(n)

        def visit_UnaryOp(self, n):
            if n.op in ("++", "--", "p++", "p--") and isinstance(n.expr, (c_ast.ID, c_ast.StructRef)):
                b = base(n.expr)
                if b:
                    names.add(b)
            self.generic_visit(n)
    if node is not None:
        V().visit(node)
    return names


@dataclass
class LoopShape:
    node: object
    body: object
    modified: set


def single_loop(prog, fname: str) -> LoopShape | None:
    """The function's only loop, if it has exactly one, not nested, and its callees are loop-free."""
    fn = prog[fname]
    loops = _loops(fn.body)
    if len(loops) != 1:
        return None
    lp = loops[0]
    if _loops(lp.stmt):
        return None
    if _callee_loops(prog, fname, set()):
        return None
    cond = lp.cond
    nxt = getattr(lp, "next", None)
    mod = _assigned(lp.stmt) | _assigned(cond) | _assigned(nxt)
    return LoopShape(lp, lp.stmt, mod)


def _callee_loops(prog, fname, seen) -> bool:
    class V(c_ast.NodeVisitor):
        found = []

        def visit_FuncCall(self, n):
            if isinstance(n.name, c_ast.ID):
                self.found.append(n.name.name)
            self.generic_visit(n)
    v = V()
    v.found = []
    v.visit(prog[fname].body)
    for c in v.found:
        if c in prog.functions and c not in seen:
            seen.add(c)
            if _loops(prog[c].body) or _callee_loops(prog, c, seen):
                return True
    return False


# ------------------------------------------------------------- the havoc interpreter


class HavocInterp(CInterp):
    """CInterp that cuts one loop (by body identity) at its head: see the module docstring."""

    def __init__(self, prog, ctx, mem, regions, shape: LoopShape, tag: str):
        super().__init__(prog, ctx, mem, regions)
        self.shape = shape
        self.tag = tag
        self.rec = None

    # state vector: [(key, term)] for modified locals (leaf terms) and writable memory
    def _cells(self):
        out = {}
        for scope in self.scopes:
            for name, cell in scope.items():
                out[name] = cell      # inner scopes shadow outer ones
        return out

    def _leaves(self, prefix, v):
        if isinstance(v, IntV):
            return [(prefix, v.term)]
        if isinstance(v, PtrV):
            return [(prefix + "@off", v.off)]
        if isinstance(v, StructV):
            out = []
            for f in sorted(v.fields):
                out += self._leaves(f"{prefix}.{f}", v.fields[f])
            return out
        raise CUnsupported(f"loop-modified local of kind {type(v).__name__}")

    def _fresh(self, prefix, v):
        if isinstance(v, IntV):
            return IntV(z3.BitVec(f"{self.tag}h!{prefix}", v.bits), v.bits, v.signed)
        if isinstance(v, PtrV):
            return PtrV(v.region, z3.BitVec(f"{self.tag}h!{prefix}@off", 64), v.null, v.elem, v.const)
        if isinstance(v, StructV):
            return StructV(v.name, {f: self._fresh(f"{prefix}.{f}", x) for f, x in v.fields.items()})
        raise CUnsupported(f"loop-modified local of kind {type(v).__name__}")

    def _mem_keys(self):
        return sorted(k for k in self.mem if k not in self.readonly and not k.startswith("@"))

    def state(self):
        cells = self._cells()
        vec = []
        for name in sorted(self.shape.modified):
            if name in cells:
                vec += self._leaves(name, cells[name][0])
        for k in self._mem_keys():
            vec.append(("mem:" + k, self.mem[k]))
        return vec

    def _havoc(self):
        cells = self._cells()
        for name in self.shape.modified:
            if name in cells:
                cells[name][0] = self._fresh(name, cells[name][0])
        for k in self._mem_keys():
            a = self.mem[k]
            self.mem[k] = z3.Array(f"{self.tag}h!mem!{k}", a.domain(), a.range())

    def _loop(self, cond, body, step, test_first=True):
        if self.depth != 1 or body is not self.shape.body or self.rec is not None:
            return super()._loop(cond, body, step, test_first)
        rec = self.rec = {"k_entry": len(self.ctx.pc), "entry": self.state()}
        self._havoc()
        rec["head"] = self.state()
        rec["k_head"] = len(self.ctx.pc)
        if test_first and cond is not None and not self.ctx.branch(self.cond(cond)):
            rec["exit"] = True
            return
        try:
            self.exec(body)
        except _Break:
            rec["exit"] = True
            return
        except _Continue:
            pass
        if step is not None:
            self.eval(step)
        if not test_first and not self.ctx.branch(self.cond(cond)):
            rec["exit"] = True
            return
        rec["next"] = self.state()
        if [k for k, _ in rec["next"]] != [k for k, _ in rec["head"]]:
            raise CUnsupported("memory allocated inside a loop")
        raise _BackEdge()


@dataclass
class CopyPaths:
    early: list = field(default_factory=list)   # (pc list, Outcome)      no loop reached
    entry: list = field(default_factory=list)   # (prefix pc, entry vec)  reached the loop
    back: list = field(default_factory=list)    # (pc after head, next vec)
    exit: list = field(default_factory=list)    # (pc after head, Outcome)
    head: list | None = None                    # [(key, term)] head-state symbols
    ub: list = field(default_factory=list)      # (pc, after_head, message)  undefined behaviour
    unsupported: str = ""


def explore_copy(prog, inputs: CInputs, fname: str, shape: LoopShape, tag: str, base, loop_cap=8) -> CopyPaths:
    """All paths of one copy, with its loop cut at the head."""
    def run(ctx):
        it = HavocInterp(prog, ctx, inputs.mem, inputs.regions, shape, tag)
        try:
            v = it.call(fname, [inputs.args[n] for n, _ in inputs.fn.params])
            out = Outcome("ret", v, post=it.mem)
        except _BackEdge:
            out = Outcome("back")
        except UBSignal as e:
            out = Outcome("ub", post=it.mem, msg=str(e))
        out.rec = it.rec
        out.regions = it.regions
        return out
    cp = CopyPaths()
    for p in explore(run, base, loop_cap=loop_cap, merge=False):
        o, rec = p.outcome, p.outcome.rec
        if o.kind == "bound":
            cp.unsupported = "a loop outside the cut one exceeded the bound"
            return cp
        if rec is not None:
            if cp.head is None:
                cp.head = rec["head"]
            elif [k for k, _ in cp.head] != [k for k, _ in rec["head"]]:
                cp.unsupported = "loop-head state differs between paths"
                return cp
            cp.entry.append((p.pc[:rec["k_entry"]], rec["entry"]))
        if o.kind == "back":
            cp.back.append((p.pc[rec["k_head"]:], rec["next"]))
        elif o.kind == "ret":
            if rec is None:
                cp.early.append((p.pc, o))
            else:
                cp.exit.append((p.pc[rec["k_head"]:], o))
        elif o.kind == "ub":   # the relational checks ignore them (check A covers UB); summaries use them
            cp.ub.append((p.pc if rec is None else p.pc[rec["k_head"]:], rec is not None, o.msg))
    # deduplicate entry prefixes (several paths share one)
    seen, ent = set(), []
    for pc, vec in cp.entry:
        key = (tuple(str(c) for c in pc), tuple(str(t) for _, t in vec))
        if key not in seen:
            seen.add(key)
            ent.append((pc, vec))
    cp.entry = ent
    return cp


# ------------------------------------------------------------------ the prover


@dataclass
class ProofResult:
    proved: bool
    reason: str = ""
    invariant: list = field(default_factory=list)


def _And(cs):
    cs = list(cs)
    return z3.And(cs) if cs else z3.BoolVal(True)


def _Or(cs):
    cs = list(cs)
    return z3.Or(cs) if cs else z3.BoolVal(False)


def _sat(*fs) -> str:
    deadline.check()
    s = z3.Solver()
    s.set("timeout", deadline.ms_left())
    s.add(*fs)
    r = s.check()
    if r == z3.unknown:
        return "unknown"
    return "sat" if r == z3.sat else "unsat"


def _subst(term, head, vec):
    return z3.substitute(term, *[(h, v) for (_, h), (_, v) in zip(head, vec) if not h.eq(v)])


def _candidates(h1, h2, in1: CInputs, in2: CInputs):
    """Relational and unary candidate invariants over the two head states."""
    cands = []
    for (k, a), (_, b) in zip(h1, h2):
        if a.sort() == b.sort():
            cands.append((f"{k}₁ = {k}₂", a == b))
    for h, inp, i in ((h1, in1, "₁"), (h2, in2, "₂")):
        for k, t in h:
            if k.startswith("mem:") and k[4:] in inp.mem and inp.mem[k[4:]].sort() == t.sort():
                cands.append((f"{k}{i} unchanged", t == inp.mem[k[4:]]))
            arg = inp.args.get(k)
            if isinstance(arg, IntV) and arg.term.sort() == t.sort():
                cands.append((f"{k}{i} = parameter", t == arg.term))
    return cands


def prove_lockstep(prog, fname: str, in1: CInputs, in2: CInputs, shape: LoopShape,
                   pre, post, base1, base2, loop_cap=8) -> ProofResult:
    """Prove  pre(in1, in2) ∧ run1 ∧ run2  ⇒  post(o1, o2)  for all input sizes.

    `pre` is a z3 formula over both copies' inputs; `post(o1, o2)` builds a z3 formula from
    two `ret` outcomes; `base1/base2` constrain each copy's inputs (its domain, unbounded)."""
    c1 = explore_copy(prog, in1, fname, shape, "p1.", [base1], loop_cap)
    c2 = explore_copy(prog, in2, fname, shape, "p2.", [base2], loop_cap)
    for c in (c1, c2):
        if c.unsupported:
            return ProofResult(False, c.unsupported)
    pre = z3.And(pre, base1, base2)

    # pairs of early paths (no loop): plain relational query, unbounded
    for pc1, o1 in c1.early:
        for pc2, o2 in c2.early:
            r = _sat(pre, _And(pc1), _And(pc2), z3.Not(post(o1, o2)))
            if r != "unsat":
                return ProofResult(False, f"early-return pair: {r}")
    if c1.head is None and c2.head is None:
        return ProofResult(True, "no loop on any path")
    # an early path paired with a looping one: the runs are not aligned
    for pc1, _ in c1.early:
        for pc2, _ in c2.entry:
            if _sat(pre, _And(pc1), _And(pc2)) != "unsat":
                return ProofResult(False, "one copy returns before the loop, the other enters it")
    for pc2, _ in c2.early:
        for pc1, _ in c1.entry:
            if _sat(pre, _And(pc1), _And(pc2)) != "unsat":
                return ProofResult(False, "one copy returns before the loop, the other enters it")
    if c1.head is None or c2.head is None:
        return ProofResult(False, "only one copy reaches the loop")
    h1, h2 = c1.head, c2.head

    # Houdini: initiation
    cands = _candidates(h1, h2, in1, in2)
    entry_pairs = [(pc1, v1, pc2, v2) for pc1, v1 in c1.entry for pc2, v2 in c2.entry]
    kept = []
    for name, c in cands:
        ok = True
        for pc1, v1, pc2, v2 in entry_pairs:
            ci = _subst(_subst(c, h1, v1), h2, v2)
            if _sat(pre, _And(pc1), _And(pc2), z3.Not(ci)) != "unsat":
                ok = False
                break
        if ok:
            kept.append((name, c))
    # Houdini: consecution under one lockstep iteration
    back_pairs = [(pc1, n1, pc2, n2) for pc1, n1 in c1.back for pc2, n2 in c2.back]
    changed = True
    while changed:
        changed = False
        inv = _And(c for _, c in kept)
        survivors = []
        for name, c in kept:
            ok = True
            for pc1, n1, pc2, n2 in back_pairs:
                cn = _subst(_subst(c, h1, n1), h2, n2)
                if _sat(pre, inv, _And(pc1), _And(pc2), z3.Not(cn)) != "unsat":
                    ok = False
                    break
            if ok:
                survivors.append((name, c))
            else:
                changed = True
        kept = survivors
    inv = _And(c for _, c in kept)
    names = [n for n, _ in kept]

    # alignment: under the invariant, both copies iterate or both leave
    back1, back2 = _Or(_And(pc) for pc, _ in c1.back), _Or(_And(pc) for pc, _ in c2.back)
    exit1, exit2 = _Or(_And(pc) for pc, _ in c1.exit), _Or(_And(pc) for pc, _ in c2.exit)
    for a, b in ((back1, exit2), (exit1, back2)):
        if _sat(pre, inv, a, b) != "unsat":
            return ProofResult(False, "lockstep alignment not provable", names)
    # the obligation on every pair of exit paths
    for pc1, o1 in c1.exit:
        for pc2, o2 in c2.exit:
            r = _sat(pre, inv, _And(pc1), _And(pc2), z3.Not(post(o1, o2)))
            if r != "unsat":
                return ProofResult(False, f"postcondition not provable from the invariant ({r})", names)
    return ProofResult(True, "proved with a relational invariant", names)


def unbounded_inputs(fn, tag: str) -> CInputs:
    """Symbolic inputs without the `size <= N` caps of bounded checking."""
    inp = make_c_inputs(fn, 1, tag)
    return CInputs(inp.fn, inp.args, inp.mem, inp.regions, [], tag)

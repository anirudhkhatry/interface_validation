"""Unbounded proofs on the CBMC back end with CBMC's code contracts (docs/milestones/CBMC_proof.md).

    prove_a(cx, name)  -> Proof | None     check A of `name` for every input size
    prove_b(cx, name)  -> Proof | None     check B by the summary route (two copies, the call replaced
                                           by the proved contract)
    unwound(cx, name)  -> int | None       an unwind bound covering every loop with a constant trip count

Check A as a function contract (`--enforce-contract f`). The contract of `f` is emitted as a
redeclaration after the C sources:

    requires   D                                   (each clause guarded by its read validity)
    assigns    the objects behind f's writable pointer parameters (and their pointer fields), the
               mutable globals
    ensures    valid(reads of β) ∧ Obl              (Return = __CPROVER_return_value, Pre(e) reads the
                                                    harness's snapshot of the inputs, Sum a ghost array)

and checked from a harness `main` like harness.harness_a's, but with *unbounded* inputs (a pointer is
NULL or a fresh block of any size the CBMC object model holds). Every loop of `f` gets
`__CPROVER_loop_invariant` / `__CPROVER_decreases` clauses in a *copy* of the C source
(`--apply-loop-contracts`); other loops (callees, helpers) must be fully unwound
(`--unwinding-assertions`). The proof holds when every property of the instrumented program passes:
CBMC's undefined-behaviour checks, the ensures and assigns checks, the loop invariants (base and step),
the loop assigns, the unwinding assertions, and — where claimed — the decreases clauses (termination;
otherwise the obligations are partial correctness and termination is reported as assumed).

Spec terms without loops (CBMC's contract clauses must be side-effect free and loop invariants may
not call functions):
    seq = seq        len₁ = len₂ ∧ ∀q < len₁. p₁[q] = p₂[q]           (__CPROVER_forall)
    FrameOutside     ∀q < |obj(p)|. q - off ∉ [0, n) ⇒ obj(p)[q] = sa_pre(obj(p))[q]
    Sum(Pre(s))      G_k[off + len] - G_k[off] with a ghost prefix-sum array G_k per input block k:
                     G_k[0] = 0 ∧ ∀q < n_k. G_k[q+1] = G_k[q] + pre_k[q]  (assumed: it defines G_k)
Quantifiers with symbolic bounds need an SMT back end: these runs use `cbmc --z3` (the SAT back end
answers FAILURE on them: sound, but no proof). Other spec terms (Count, Set, Sorted, Reverse, Push,
Strip, Init, CStr, Sum over the post-state) have no loop-free encoding here: a translation gap.

Loop invariants: templates instantiated per loop from the C AST (the C-level twins of
summaries.py's M2/M3 templates: bounds, guard bounds, prefix sums — wrapping, exact, continuing from
the loop entry —, overflow bounds, prefix copies, suffix frames), filtered by one bounded run that
asserts every candidate at every visit of the loop head (true on all executions within N), then
checked together; a loop whose base or step check fails is re-done greedily (Houdini on CBMC: add one
candidate at a time, keep it if the loop's checks still pass). Candidates our own prover kept
(summaries.prove's names) are tried first when available.

Check B by summaries: two copies, `D(x₁) ∧ D(x₂) ∧ α(x₁) = α(x₂)`, both calls replaced by the proved
contract (`--replace-call-with-contract f`: requires asserted, assigns havocked, ensures assumed),
plus congruence of Sum (`s₁ = s₂ ⇒ Sum(s₁) = Sum(s₂)` for the Sum terms of the obligations: a fact of
the mathematical function, which the ghost arrays do not give without induction), then
`assert β(x₁, r₁) = β(x₂, r₂)`.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from pycparser import c_ast, c_generator

from .. import dsl
from ..types import CInt, CPtr, CStruct, CVoid
from . import harness as H
from .runner import UB_FLAGS
from .translate import CVal, Ctx, TranslationGap, c_spelling, int_ctype, int_shape, tag

HERE = Path(__file__).resolve().parent
PROOF_TIMEOUT_S = 120.0         # per CBMC run of a proof
PROOF_BUDGET_S = 300.0          # per function (all Houdini rounds)
MAX_TRIP = 256                  # constant trip counts unwound by `unwound`
GREEDY_MAX = 24                 # candidates tried one by one per loop


@dataclass
class Proof:
    ok: bool
    detail: str
    terminates: bool = False
    invariants: dict = field(default_factory=dict)     # loop line -> [candidate names]
    seconds: float = 0.0


# ====================================================================== loop-free spec terms


class PCtx(Ctx):
    """translate.Ctx with loop-free encodings of the spec terms (see the module docstring)."""

    def __init__(self, structs, builder):
        super().__init__(structs)
        self.b = builder
        self.q = 0
        self.sums: list = []          # Sum applications: (tag, seq CVal, sum expr)
        self.pre_map: dict = {}       # pointer expression -> its snapshot pointer (static)
        self._read_state = None

    def fresh_q(self) -> str:
        self.q += 1
        return f"sa_q{self.q}"

    def mem(self, p, state, elem_c):
        self._read_state = state
        if state == "pre" and not self.pre_live:
            mp = self.pre_ptr(p)
            if mp is not None:
                self.uses_pre = True
                return f"(({elem_c} *){mp})"
        return super().mem(p, state, elem_c)

    def pre_ptr(self, p: str):
        """The snapshot pointer of `p` when it is statically known (`pre_map`: a parameter or harness
        variable holding the base of input block k): no pointer-object dispatch inside quantifiers."""
        key = p.strip()
        while key.startswith("(") and key.endswith(")") and _balanced(key[1:-1]):
            key = key[1:-1].strip()
        return self.pre_map.get(key)

    def eq(self, a: CVal, b: CVal, same_run=False) -> str:
        sa, sb = a.shape, b.shape
        if sa[0] == "seq" and sb[0] == "seq":
            if sa[1:3] != sb[1:3]:
                raise TranslationGap(f"sequences of different element types {sa} / {sb}")
            if sa[3] != "seq" or sb[3] != "seq":
                raise TranslationGap("Set / Sorted equality has no loop-free encoding (CBMC proofs)")
            q = self.fresh_q()
            (pa, la), (pb, lb) = _seq_parts(a.expr), _seq_parts(b.expr)
            return (f"(({la}) == ({lb}) && __CPROVER_forall {{ uint64_t {q}; "
                    f"({q} < ({la})) ==> (({pa})[{q}] == ({pb})[{q}]) }})")
        return super().eq(a, b, same_run)

    def tr(self, t, state=None) -> CVal:
        if type(t).__name__ == "CStr":
            raise TranslationGap("CStr has no loop-free encoding (CBMC proofs)")
        if isinstance(t, (dsl.Strip, dsl.CountOf, dsl.SetOf, dsl.SortedOf, dsl.Reverse, dsl.Push, dsl.Init)):
            raise TranslationGap(f"{type(t).__name__} has no loop-free encoding (CBMC proofs)")
        if isinstance(t, dsl.SumOf):
            self._read_state = None
            s = self.tr(t.s, state)
            if s.shape[0] != "seq" or s.shape[3] != "seq":
                raise TranslationGap(f"{dsl.pretty(t)}: not a sequence")
            if self._read_state != "pre":
                raise TranslationGap("Sum over the post-state has no ghost encoding (CBMC proofs)")
            tg = tag(s.shape[1], s.shape[2])
            self.b.need_sum.add(tg)
            e = f"sa_gsum_{tg}(({s.expr}).p, ({s.expr}).len)"
            self.sums.append((tg, s, e))
            return CVal(e, int_shape(128, True))
        return super().tr(t, state)

    def pred(self, p, state) -> str:
        if isinstance(p, dsl.FrameOutside):
            v = self._ptr(self.tr(p.p, "pre"))
            elem = v.shape[1].elem
            if not isinstance(elem, CInt):
                raise TranslationGap("FrameOutside over a struct region")
            n = self.as_u64(self.tr(p.n, "pre"))
            self.uses_pre = True
            et = int_ctype(elem.bits, elem.signed)
            q = self.fresh_q()
            cur = f"((const {et} *)({v.expr}) - __CPROVER_POINTER_OFFSET({v.expr}) / sizeof({et}))"
            mp = self.pre_ptr(v.expr)
            pre = (f"((const {et} *){mp})" if mp is not None else
                   f"((const {et} *)sa_pre({v.expr}) - __CPROVER_POINTER_OFFSET({v.expr}) / sizeof({et}))")
            size = f"__CPROVER_OBJECT_SIZE({v.expr}) / sizeof({et})"
            if mp is not None:
                cur = f"((const {et} *)({v.expr}))"
                size = f"({mp.replace('sa_sh_', 'sa_osz_')}) / sizeof({et})"
            off = "0" if mp is not None else f"__CPROVER_POINTER_OFFSET({v.expr}) / sizeof({et})"
            return (f"(({v.expr}) == 0 || __CPROVER_forall {{ uint64_t {q}; ({q} < {size} "
                    f"&& (uint64_t)({q} - {off}) >= {n}) ==> ({cur}[{q}] == {pre}[{q}]) }})")
        return super().pred(p, state)


def _balanced(s: str) -> bool:
    d = 0
    for c in s:
        d += c == "("
        d -= c == ")"
        if d < 0:
            return False
    return d == 0


def _seq_parts(e: str) -> tuple:
    """(pointer, length) C expressions of a sequence view without compound literals (CBMC's SMT
    back end does not support them inside quantifiers)."""
    m = re.match(r"^\(\(struct seq_\w+\)\{ (.*) \}\)$", e, re.S)
    if m:
        body = m.group(1)
        depth = 0
        for i, c in enumerate(body):
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            elif c == "," and depth == 0:
                p, n = body[:i].strip(), body[i + 1:].strip()
                if "){" not in p + n:
                    return p, n
                break
    if "){" in e:
        raise TranslationGap("a sequence value built by a compound literal inside a quantifier")
    return f"({e}).p", f"({e}).len"


# ====================================================================== proof harnesses


class PBuilder(H.Builder):
    """harness.Builder for proofs: unbounded blocks, goals as assertions, ghost prefix sums."""

    def __init__(self, project, structs, bounded=False):
        super().__init__(project, structs, "assert")
        self.ctx = PCtx(structs, self)
        self.bounded = bounded          # blocks <= N (the bounded candidate filter)
        self.blocks: list = []          # k -> (elem C type, size var)
        self.need_sum: set = set()
        self.ghosts_emitted = False
        self.ghost_tags: set = set()
        self.quant_ghosts = True        # define G_k by a quantified recurrence (else: instances only)
        self.param_block: dict = {}

    def goal(self, key, cond, message):
        msg = message.replace('"', "'").replace("\\", "/")[:200]
        self.emit(f'__CPROVER_assert(!({cond}), "sa_goal {key}: {msg}");')

    def block(self, elem, rid, depth):
        if depth > H.MAX_PTR_DEPTH:
            raise TranslationGap(f"{rid}: pointers nested deeper than {H.MAX_PTR_DEPTH}")
        self.exhaustive_inputs = False
        n, null, b = self.fresh("n"), self.fresh("null"), self.fresh("blk")
        ec = c_spelling(elem)
        if ec.startswith("const "):
            ec = ec[len("const "):]
        bound = f"{n} <= {self.N}" if self.bounded else f"{n} <= __CPROVER_max_malloc_size / sizeof({ec})"
        self.emit(f"size_t {n}; __CPROVER_assume({bound});")
        self.emit(f"_Bool {null};")
        self.emit(f"{ec} *{b} = {null} ? 0 : ({ec} *)malloc({n} * sizeof({ec}));")
        self.emit(f"__CPROVER_assume({null} || {b} != 0);")
        k = len(self.objs)
        self.objs.append(rid)
        self.blocks.append((elem, n))
        self.emit(f"sa_obj_{k} = {b}; sa_osz_{k} = {b} ? {n} * sizeof({ec}) : 0; sa_len_{k} = {b} ? {n} : 0;")
        if isinstance(elem, CStruct):
            # the first N elements get their pointer fields' own blocks; further elements of an
            # unbounded block keep nondet pointer fields (invalid pointers for CBMC: any use of them
            # fails a pointer check, so no proof can rest on them)
            for i in range(self.N):
                self.emit(f"if ({b} && {i} < {n}) {{")
                self.fill_struct(f"{b}[{i}]", elem, f"{rid}[{i}]", depth)
                self.emit("}")
        return b

    def snapshot_and_ghosts(self):
        """The pre-state snapshot of every block and the ghost prefix sums (before D is assumed:
        memory does not change until the call)."""
        self.body.append(("proof-snapshot",))

    # ------------------------------------------------------------ assembly
    def source(self, sources, contract="") -> H.Harness:
        head = ["/* generated by semadapt/cbmc/contracts.py */",
                "#include <stdint.h>", "#include <stdbool.h>", "#include <stddef.h>", "#include <stdlib.h>",
                "#include <string.h>", "#include <limits.h>"]
        head.append(f'#include "{HERE / "sa_builtins.h"}"')
        nb = len(self.objs)
        head.append("static int sa_cur;")
        for k in range(nb):     # before the C copy: its loop invariants read them
            head.append(f"static void *sa_obj_{k}; static size_t sa_osz_{k}; static void *sa_sh_{k}; "
                        f"static size_t sa_len_{k}; static __int128 *sa_G_{k};")
        head += [f'#include "{Path(s).resolve()}"' for s in sources]
        head += [f'#include "{H.spec_header()}"', f'#include "{HERE / "sa_rt.h"}"']
        head += [d for d in self.ctx.types.values() if d]
        head.append("static _Bool sa_sink;")
        # sa_pre(p) as an expression: quantifier bodies (seq equality, FrameOutside) may not call functions
        pre = "(const void *)(p)"
        for k in reversed(range(nb)):
            pre = (f"(sa_sh_{k} && __CPROVER_same_object((p), sa_obj_{k}) ? (const void *)((const char *)sa_sh_{k} + "
                   f"__CPROVER_POINTER_OFFSET(p)) : {pre})")
        head.append(f"#define sa_pre(p) {pre}")
        for tg in sorted(self.need_sum):
            et = _et(tg)
            head.append(f"static __int128 sa_gsum_{tg}(const {et} *p, uint64_t n) {{")
            head.append("    size_t o;")
            for k, (elem, _) in enumerate(self.blocks):
                if isinstance(elem, CInt) and tag(elem.bits, elem.signed) == tg:
                    head.append(f"    if (sa_G_{k} && (__CPROVER_same_object(p, sa_sh_{k}) || "
                                f"__CPROVER_same_object(p, sa_obj_{k}))) {{ o = __CPROVER_POINTER_OFFSET(p) / "
                                f"sizeof({et}); return (__int128)((unsigned __int128)sa_G_{k}[o + n] - "
                                f"(unsigned __int128)sa_G_{k}[o]); }}")
            head.append("    __int128 unknown; return unknown;\n}")
        head += [d for d in self.ctx.funcs.values() if d]
        if contract:
            head.append(contract)
        head.append("int main(void) {")
        lines = list("\n".join(head).split("\n"))
        for item in self.body:
            if isinstance(item, tuple) and item[0] in ("snapshot", "proof-snapshot"):
                if item[0] == "snapshot" and self.ghosts_emitted:
                    continue
                self.ghosts_emitted = True
                for k, (elem, n) in enumerate(self.blocks):
                    lines.append(f"    sa_sh_{k} = sa_obj_{k} ? sa_rt_copy(sa_obj_{k}, sa_osz_{k}) : 0;")
                    if isinstance(elem, CInt) and tag(elem.bits, elem.signed) in self.need_sum | self.ghost_tags:
                        et = c_spelling(elem)
                        rec = (f" __CPROVER_assume(__CPROVER_forall {{ size_t sa_g; (sa_g < sa_len_{k}) ==> "
                               f"(sa_G_{k}[sa_g + 1] == (__int128)((unsigned __int128)sa_G_{k}[sa_g] + (unsigned __int128)"
                               f"(__int128)(({et} *)sa_sh_{k})[sa_g])) }});" if self.quant_ghosts else "")
                        lines.append(f"    if (sa_obj_{k}) {{ sa_G_{k} = (__int128 *)sa_rt_alloc((sa_len_{k} + 1) * "
                                     f"sizeof(__int128)); sa_G_{k}[0] = 0;{rec} }}")
            elif isinstance(item, tuple):
                continue
            else:
                lines.append("    " + item)
        lines += ["    return 0;", "}", ""]
        return H.Harness("\n".join(lines), "assert", [], self.inputs, self.copies, self.exhaustive_inputs)


def _et(tg: str) -> str:
    return int_ctype(int(tg[1:]), tg[0] == "i")


# ====================================================================== function contracts


def _writable_targets(fn, prog, vars_: dict) -> list:
    """assigns targets: the objects behind writable pointer parameters (and their pointer fields),
    the mutable globals."""
    out = []
    for p, t in fn.params:
        if isinstance(t, CPtr) and not isinstance(t.elem, CVoid):
            v = p
            if not t.const:
                out.append(f"{v} != 0: __CPROVER_object_whole({v})")
            if isinstance(t.elem, CStruct):
                for f, ft in t.elem.fields:
                    if isinstance(ft, CPtr) and not ft.const:
                        out.append(f"{v} != 0 && {v}->{f} != 0: __CPROVER_object_whole({v}->{f})")
        elif isinstance(t, CStruct):
            for f, ft in t.fields:
                if isinstance(ft, CPtr) and not ft.const:
                    out.append(f"{p}.{f} != 0: __CPROVER_object_whole({p}.{f})")
    for g in sorted(getattr(prog, "mutable_globals", {}) or {}):
        out.append(g)
    return out


def _prototype(cx, fn) -> str:
    """The declarator of `fn` exactly as the C source spells it (a redeclaration must agree with the
    definition), from the definition's text; else printed from the cfront types."""
    path, line = _locate(cx.project, fn.line) if fn.line else (None, None)
    if path is not None:
        # comments blanked (offsets and line breaks kept), so the scan below never starts inside one
        text = re.sub(r"/\*.*?\*/|//[^\n]*", lambda m: re.sub(r"[^\n]", " ", m.group(0)), path.read_text(), flags=re.S)
        lines = text.split("\n")
        start = sum(len(l) + 1 for l in lines[:line - 1])
        m = re.compile(rf"\b{re.escape(fn.name)}\s*\(").search(text, start)
        if m is not None and text.count("\n", start, m.start()) <= 3:
            close = _match_paren(text, m.end() - 1)
            k = start
            while k > 0 and text[k - 1] not in ";}" and not _pp_line_end(text, k):
                k -= 1
            head = text[k:close + 1] if close > 0 else ""
            head = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", head, flags=re.S)).strip()
            if head and "{" not in head and "#" not in head:
                return re.sub(r"\b(inline|__inline__|__inline)\b", "", head)
    from ..types import c_decl
    ps = ", ".join(c_decl(t, p) for p, t in fn.params) or "void"
    return c_decl(fn.ret, f"{fn.name}({ps})")


def _pp_line_end(text: str, k: int) -> bool:
    """Is offset k the start of a line that follows a preprocessor line?"""
    if text[k - 1] != "\n":
        return False
    prev = text.rfind("\n", 0, k - 1) + 1
    return text[prev:k].lstrip().startswith("#")


def static_pre(b: PBuilder, fn, prefixes):
    for p, t in fn.params:
        ks = [b.objs.index(f"{px}.{p}") if f"{px}.{p}" in b.objs else None for px in prefixes]
        if isinstance(t, CPtr) and None not in ks:
            b.ctx.pre_map[p] = f"sa_sh_{ks[0]}" if len(ks) == 1 else \
                "(" + " : ".join(f"sa_cur == {i + 1} ? sa_sh_{k}" for i, k in enumerate(ks[:-1])) + f" : sa_sh_{ks[-1]})"
            for px, k in zip(prefixes, ks):
                b.ctx.pre_map[f"{px}_{p}"] = f"sa_sh_{k}"


def contract_clauses(b: PBuilder, cx, name: str, prefixes=("x",), only_for_beta=False) -> tuple:
    """(requires, ensures, assigns) C texts of `name`'s contract over its parameter names. Pre-state
    reads of a pointer parameter go to the snapshot of the block it points to in the harness copy
    being called (`prefixes`: the copies; with two, the harness sets `sa_cur` before each call)."""
    fn, m = cx.prog[name], cx.contracts[name]
    static_pre(b, fn, prefixes)
    pv = {p: (p, t) for p, t in fn.params}
    ctx = b.ctx
    # requires: D, clause by clause, each after its reads (the harness assumes them the same way)
    ctx.vars, ctx.ret, ctx.pre_live = dict(pv), None, True
    ctx.side = []
    req = []
    for d in m.domain:
        c = ctx.pred(d, "pre")
        for g, s, _ in _dedup(ctx.side):
            req.append(f"(!({g}) || ({s}))")
        ctx.side = []
        req.append(c)
    # ensures: valid reads of beta, then the obligations
    ret = None if isinstance(fn.ret, CVoid) else ("__CPROVER_return_value", fn.ret)
    ctx.vars, ctx.ret, ctx.pre_live = dict(pv), ret, False
    ctx.side = []
    ctx.tr(m.gamma_ret, None)
    for t in m.gamma_post.values():
        ctx.tr(t, None)
    obligations = list(m.obligations)
    if only_for_beta:       # replace mode: fewer assumed ensures (sound), easier for the solver
        posted = set()
        for t in [m.gamma_ret] + list(m.gamma_post.values()):
            for sub in dsl.subterms(t):
                if isinstance(sub, dsl.Post):
                    posted |= dsl.free_vars(sub.e)
        obligations = [o for o in obligations if not isinstance(o, dsl.FrameOutside) and
                       not (isinstance(o, dsl.Frame) and not dsl.free_vars(o.e) & posted)]
    obls = [ctx.pred(o, None) for o in obligations]
    ens = [f"(!({g}) || ({s}))" for g, s, _ in _dedup(ctx.side)] + obls
    ctx.side = []
    return req, ens, _writable_targets(fn, cx.prog, pv)


def _dedup(side):
    seen, out = set(), []
    for g, c, msg in side:
        if (g, c) not in seen:
            seen.add((g, c))
            out.append((g, c, msg))
    return out


def contract_text(cx, fn, req, ens, assigns) -> str:
    parts = [_prototype(cx, fn)]
    for r in req:
        parts.append(f"__CPROVER_requires({r})")
    # target groups (conditional or not) are separated by ';'
    parts.append(f"__CPROVER_assigns({'; '.join(assigns)})" if assigns else "__CPROVER_assigns()")
    for e in ens:
        parts.append(f"__CPROVER_ensures({e})")
    return "\n".join(parts) + ";"


# ====================================================================== C copies with loop contracts


@dataclass
class Loop:
    node: object
    kind: str                 # for | while
    line: int                 # line in its own file
    file: Path
    hdr_open: int             # offset of '(' of the header in the file text
    hdr_close: int            # offset of the matching ')'
    cands: list = field(default_factory=list)      # [(name, C expr)]
    extra: set = field(default_factory=set)        # names of the stage-2 (bound family) candidates
    ranks: list = field(default_factory=list)      # [C expr]
    keep: list = field(default_factory=list)       # chosen candidates
    inject: list = field(default_factory=list)     # instances of ghost definitions assumed at the head
    rank: str | None = None


def _file_lines(project) -> list:
    """[(path, first line in the concatenated source, number of lines)] (project.load_project)."""
    out, start = [], 1
    for p in H._sources(project):
        n = p.read_text().count("\n") + 1
        out.append((p, start, n))
        start += n
    return out


def _locate(project, line: int):
    for p, start, n in _file_lines(project):
        if start <= line < start + n:
            return p, line - start + 1
    return None, None


def _match_paren(text: str, i: int) -> int:
    """Offset of the ')' matching the '(' at i (strings, chars and comments skipped)."""
    depth, k = 0, i
    while k < len(text):
        c = text[k]
        if c in "\"'":
            q = c
            k += 1
            while k < len(text) and text[k] != q:
                k += 2 if text[k] == "\\" else 1
        elif text.startswith("/*", k):
            k = text.find("*/", k) + 1
            if k == 0:
                return -1
        elif text.startswith("//", k):
            k = text.find("\n", k)
            if k < 0:
                return -1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return k
        k += 1
    return -1


def find_loops(cx, name: str) -> list:
    """The loops of `name` in source order, located in their file's text; TranslationGap for a
    do-while or a loop the text does not show (macro expansion)."""
    fn = cx.prog[name]
    out = []

    class V(c_ast.NodeVisitor):
        def generic_visit(self, node):
            if isinstance(node, (c_ast.For, c_ast.While, c_ast.DoWhile)):
                out.append(node)
            for c in node:
                self.visit(c)
    V().visit(fn.body)
    loops = []
    for node in out:
        if isinstance(node, c_ast.DoWhile):
            raise TranslationGap("do-while loops get no loop contract here")
        if node.coord is None:
            raise TranslationGap("loop without a source location")
        path, line = _locate(cx.project, node.coord.line)
        if path is None:
            raise TranslationGap("loop outside the project's sources")
        text = path.read_text()
        lines = text.split("\n")
        off = sum(len(l) + 1 for l in lines[:line - 1]) + (node.coord.column or 1) - 1
        kw = "for" if isinstance(node, c_ast.For) else "while"
        if not text.startswith(kw, off):
            m = re.compile(rf"\b{kw}\b").search(lines[line - 1])
            if m is None:
                raise TranslationGap(f"loop at {path.name}:{line} is not visible in the source text (macro?)")
            off = sum(len(l) + 1 for l in lines[:line - 1]) + m.start()
        po = text.find("(", off)
        pc = _match_paren(text, po)
        if po < 0 or pc < 0:
            raise TranslationGap(f"loop header at {path.name}:{line} not found")
        loops.append(Loop(node, kw, line, path, po, pc))
    return loops


def instrumented_sources(cx, loops: list, filter_mode: bool = False) -> tuple:
    """Copies of the project sources with the loop contracts inserted (or, in `filter_mode`, every
    candidate asserted at each evaluation of the loop condition). Returns (dir, [paths])."""
    keep = os.environ.get("SEMADAPT_CBMC_KEEP")
    d = Path(tempfile.mkdtemp(prefix="sa_cbmc_src_", dir=keep or None))
    paths = []
    by_file: dict = {}
    for lp in loops:
        by_file.setdefault(lp.file, []).append(lp)
    for p in H._sources(cx.project):
        text = p.read_text()
        edits = []     # (offset, text) inserted, applied from the end
        for li, lp in enumerate(by_file.get(p, [])):
            pre = [f"__CPROVER_assume({c})" for c in lp.inject]
            if filter_mode:
                # (__CPROVER_loop_entry exists only inside loop contracts: such candidates are not filtered)
                # (quantified candidates are not filtered either: the filter runs on the SAT back end)
                pre += [f'__CPROVER_assert({c}, "sa_cand {li} {j}")' for j, (_, c) in enumerate(lp.cands)
                        if "__CPROVER_loop_entry" not in c and "__CPROVER_forall" not in c]
            if pre:
                asserts = ", ".join(pre)
                if lp.kind == "for":
                    inner = text[lp.hdr_open + 1:lp.hdr_close]
                    semis = _top_semis(inner)
                    if len(semis) != 2:
                        raise TranslationGap("for header without two ';'")
                    a, bnd = lp.hdr_open + 1 + semis[0] + 1, lp.hdr_open + 1 + semis[1]
                    cond = text[a:bnd].strip() or "1"
                    edits.append((a, bnd, f" ({asserts}, ({cond})) "))
                else:
                    cond = text[lp.hdr_open + 1:lp.hdr_close]
                    edits.append((lp.hdr_open + 1, lp.hdr_close, f"({asserts}, ({cond}))"))
            if not filter_mode:
                cl = [f" __CPROVER_loop_invariant({c})" for _, c in lp.keep] or [" __CPROVER_loop_invariant(1)"]
                if lp.rank:
                    cl.append(f" __CPROVER_decreases({lp.rank})")
                edits.append((lp.hdr_close + 1, lp.hdr_close + 1, "".join(cl) + " "))
        for a, bnd, s in sorted(edits, reverse=True):
            text = text[:a] + s + text[bnd:]
        q = d / p.name
        if q.exists():
            raise TranslationGap(f"two sources named {p.name}")
        q.write_text(text)
        paths.append(q)
    return d, paths


def _top_semis(s: str) -> list:
    depth, out = 0, []
    for i, c in enumerate(s):
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == ";" and depth == 0:
            out.append(i)
    return out


# ------------------------------------------------------------------ candidate templates

_INT_NAMES = {
    "uint8_t": (8, False), "int8_t": (8, True), "uint16_t": (16, False), "int16_t": (16, True),
    "uint32_t": (32, False), "int32_t": (32, True), "uint64_t": (64, False), "int64_t": (64, True),
    "size_t": (64, False), "ssize_t": (64, True), "uintptr_t": (64, False), "intptr_t": (64, True),
    "char": (8, True), "signed char": (8, True), "unsigned char": (8, False), "short": (16, True),
    "unsigned short": (16, False), "int": (32, True), "signed": (32, True), "unsigned": (32, False),
    "unsigned int": (32, False), "long": (64, True), "unsigned long": (64, False), "long long": (64, True),
    "unsigned long long": (64, False), "long int": (64, True), "unsigned long int": (64, False),
    "short int": (16, True), "long long int": (64, True), "unsigned long long int": (64, False),
    "bool": (8, False), "_Bool": (8, False),
}


def _int_of_decl(t) -> tuple | None:
    if isinstance(t, c_ast.TypeDecl) and isinstance(t.type, c_ast.IdentifierType):
        return _INT_NAMES.get(" ".join(n for n in t.type.names if n != "const"))
    return None


def _assigned(node) -> set:
    names = set()

    class V(c_ast.NodeVisitor):
        def visit_Assignment(self, n):
            if isinstance(n.lvalue, c_ast.ID):
                names.add(n.lvalue.name)
            self.generic_visit(n)

        def visit_UnaryOp(self, n):
            if n.op in ("++", "p++", "--", "p--") and isinstance(n.expr, c_ast.ID):
                names.add(n.expr.name)
            self.generic_visit(n)
    V().visit(node)
    return names


def _stepped(node) -> set:
    out = set()

    class V(c_ast.NodeVisitor):
        def visit_UnaryOp(self, n):
            if n.op in ("++", "p++", "--", "p--") and isinstance(n.expr, c_ast.ID):
                out.add(n.expr.name)
            self.generic_visit(n)

        def visit_Assignment(self, n):
            if n.op in ("+=", "-=") and isinstance(n.lvalue, c_ast.ID) and isinstance(n.rvalue, c_ast.Constant):
                out.add(n.lvalue.name)
            self.generic_visit(n)
    V().visit(node)
    return out


def _names(node) -> set:
    out = set()
    if node is None:
        return out

    class V(c_ast.NodeVisitor):
        def visit_ID(self, n):
            out.add(n.name)
    V().visit(node)
    return out


def _decls(node) -> dict:
    out = {}

    class V(c_ast.NodeVisitor):
        def visit_Decl(self, n):
            if n.name:
                out[n.name] = n
            self.generic_visit(n)
    V().visit(node)
    return out


def _stores(node) -> set:
    """Pointer names written through `p[e] = ...` / `*p = ...` in `node`."""
    out = set()

    class V(c_ast.NodeVisitor):
        def visit_Assignment(self, n):
            lv = n.lvalue
            if isinstance(lv, c_ast.ArrayRef) and isinstance(lv.name, c_ast.ID):
                out.add(lv.name.name)
            if isinstance(lv, c_ast.UnaryOp) and lv.op == "*" and isinstance(lv.expr, c_ast.ID):
                out.add(lv.expr.name)
            self.generic_visit(n)
    V().visit(node)
    return out


def hi_of(el) -> int:
    return (1 << (el.bits - 1)) - 1 if el.signed else (1 << el.bits) - 1


def lo_of(el) -> int:
    return -(1 << (el.bits - 1)) if el.signed else 0


def make_candidates(cx, name: str, b: PBuilder, loops: list, xvars: dict):
    """Template instances per loop (C expressions over the function's names and the harness globals
    sa_sh_k / sa_G_k / sa_len_k of the blocks the parameters point to)."""
    fn = cx.prog[name]
    gen = c_generator.CGenerator()
    fdecls = _decls(fn.body)
    modified_fn = _assigned(fn.body)
    pblock = {}           # pointer parameter -> (block k, elem CInt)
    for p, t in fn.params:
        if isinstance(t, CPtr) and isinstance(t.elem, CInt) and p not in modified_fn:
            k = b.param_block.get(p)
            if k is not None:
                pblock[p] = (k, t.elem)
    iparams = [(p, (t.bits, t.signed)) for p, t in fn.params if isinstance(t, CInt)]
    for lp in loops:
        node = lp.node
        inner = _decls(node.stmt) if node.stmt is not None else {}
        mod = sorted(_assigned(node) - set(inner))
        types = {}
        for v in mod:
            d = fdecls.get(v)
            t = _int_of_decl(d.type) if d is not None else None
            if t is None and v in dict(fn.params) and isinstance(dict(fn.params)[v], CInt):
                pt = dict(fn.params)[v]
                t = (pt.bits, pt.signed)
            if t is not None:
                types[v] = t
        ints = [v for v in mod if v in types]
        # indices: stepped by ++ / -- / += / -= somewhere in the loop, or named in the guard
        idx = [v for v in ints if v in _stepped(node) or v in _names(node.cond)]
        cands = []
        # bounds against integer parameters
        for v in ints:
            for p, _ in iparams:
                if p != v:
                    cands.append((f"{v} <= {p}", f"((__int128)({v}) <= (__int128)({p}))"))
            if types[v][1]:
                cands.append((f"0 <= {v}", f"((__int128)({v}) >= 0)"))
        # bounds from the guard
        cond = node.cond
        if isinstance(cond, c_ast.BinaryOp) and cond.op in ("<", "<=", ">", ">=", "!="):
            l, r = gen.visit(cond.left), gen.visit(cond.right)
            if cond.op in ("<", "!="):
                cands.append((f"{l} <= {r}", f"((__int128)({l}) <= (__int128)({r}))"))
            if cond.op in (">", "!="):
                cands.append((f"{l} >= {r}", f"((__int128)({l}) >= (__int128)({r}))"))
            if cond.op == "<=":
                cands.append((f"{l} <= {r} + 1", f"((__int128)({l}) <= (__int128)({r}) + 1)"))
            if cond.op == ">=":
                cands.append((f"{l} + 1 >= {r}", f"((__int128)({l}) + 1 >= (__int128)({r}))"))
            for v in ints:
                if v not in (l, r):
                    for e in {l, r}:
                        cands.append((f"{v} <= {e}", f"((__int128)({v}) <= (__int128)({e}))"))
            lp.ranks = {"<": [f"({r}) - ({l})"], "<=": [f"({r}) - ({l}) + 1"], ">": [f"({l}) - ({r})"],
                        ">=": [f"({l}) - ({r}) + 1"], "!=": [f"({r}) - ({l})", f"({l}) - ({r})"]}[cond.op]
        elif cond is not None:
            e = gen.visit(cond)
            lp.ranks = [f"({e})"]
        # prefix sums, exact sums, sums continuing from the loop entry, overflow bounds
        for a in ints:
            ta = types[a]
            ct = int_ctype(*ta)
            for i in idx:
                if i == a:
                    continue
                for p, (k, el) in pblock.items():
                    rng = f"(sa_G_{k} != 0 && {i} <= sa_len_{k})"
                    b.ghost_tags = b.ghost_tags | {tag(el.bits, el.signed)}
                    sh = f"(({c_spelling(el).replace('const ', '')} *)sa_sh_{k})"
                    for inst in (f"!(sa_G_{k} != 0 && {i} < sa_len_{k}) || sa_G_{k}[{i} + 1] == (__int128)((unsigned "
                                 f"__int128)sa_G_{k}[{i}] + (unsigned __int128)(__int128){sh}[{i}])",
                                 f"!(sa_G_{k} != 0 && 0 < {i} && {i} <= sa_len_{k}) || sa_G_{k}[{i}] == (__int128)((unsigned "
                                 f"__int128)sa_G_{k}[{i} - 1] + (unsigned __int128)(__int128){sh}[{i} - 1])"):
                        if inst not in lp.inject:
                            lp.inject.append(inst)
                    cands.append((f"{a} = Sum({p}[0:{i}]) as {ta[0]} bits",
                                  f"({rng} && {a} == ({ct})sa_G_{k}[{i}])"))
                    cands.append((f"{a} = Sum({p}[0:{i}])", f"({rng} && (__int128)({a}) == sa_G_{k}[{i}])"))
                    lp.extra |= {f"{a} = Sum({p}[0:{i}])", f"{a} <= {hi_of(el)}*{i}", f"{lo_of(el)}*{i} <= {a}"}
                    cands.append((f"{a} = {a}@entry + Sum({p}[{i}@entry:{i}]) as {ta[0]} bits",
                                  f"({rng} && __CPROVER_loop_entry({i}) <= {i} && {a} == ({ct})((unsigned __int128)"
                                  f"__CPROVER_loop_entry({a}) + (unsigned __int128)(sa_G_{k}[{i}] - "
                                  f"sa_G_{k}[__CPROVER_loop_entry({i})])))"))
                    hi = (1 << (el.bits - 1)) - 1 if el.signed else (1 << el.bits) - 1
                    lo = -(1 << (el.bits - 1)) if el.signed else 0
                    cands.append((f"{a} <= {hi}*{i}", f"((__int128)({a}) <= (__int128){hi} * (__int128)({i}))"))
                    if lo:
                        cands.append((f"{lo}*{i} <= {a}", f"((__int128)({a}) >= -(__int128){-lo} * (__int128)({i}))"))
        # prefix copies and suffix frames of written pointer parameters
        written = _stores(node)
        for w, t in fn.params:
            if w not in written or not isinstance(t, CPtr) or not isinstance(t.elem, CInt):
                continue
            kw = b.param_block.get(w)
            if kw is None:
                continue
            et = c_spelling(t.elem).replace("const ", "")
            for i in idx:
                cands.append((f"{w}[{i}:] unchanged",
                              f"__CPROVER_forall {{ size_t sa_qf; ({i} <= sa_qf && sa_qf < sa_len_{kw}) ==> "
                              f"((({et} *)sa_obj_{kw})[sa_qf] == (({et} *)sa_sh_{kw})[sa_qf]) }}"))
                for r, (kr, el) in pblock.items():
                    if r == w or (el.bits, el.signed) != (t.elem.bits, t.elem.signed):
                        continue
                    cands.append((f"{w}[0:{i}] = {r}[0:{i}]",
                                  f"({i} <= sa_len_{kw} && {i} <= sa_len_{kr} && __CPROVER_forall {{ size_t sa_qc; "
                                  f"(sa_qc < {i}) ==> ((({et} *)sa_obj_{kw})[sa_qc] == (({et} *)sa_sh_{kr})[sa_qc]) }})"))
        seen, lp.cands = set(), []
        for n_, c in cands:
            if c not in seen:
                seen.add(c)
                lp.cands.append((n_, c))


# ====================================================================== running


@dataclass
class Run:
    status: str               # pass | fail | timeout | error
    props: list               # [(id, status, description, line, file)]
    message: str = ""
    seconds: float = 0.0
    solver: str = ""


def run_proof(cx, harness_c: str, include_dirs, instrument: list, timeout: float, unwind: int,
              smt: bool = True) -> Run:
    """goto-cc + goto-instrument (instrument: its flags) + cbmc on the result."""
    t0 = time.monotonic()
    keep = os.environ.get("SEMADAPT_CBMC_KEEP")
    if keep:
        os.makedirs(keep, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="sa_cbmc_proof_", dir=keep or None))
    try:
        (d / "harness.c").write_text(harness_c)
        inc = [x for i in include_dirs for x in ("-I", str(i))]
        r = subprocess.run(["goto-cc", "harness.c", "-o", "h.goto", *inc], cwd=d, capture_output=True, text=True,
                           timeout=timeout)
        if r.returncode != 0:
            return Run("error", [], "goto-cc: " + (r.stderr or r.stdout)[-1500:], time.monotonic() - t0)
        if instrument:
            r = subprocess.run(["goto-instrument", *instrument, "h.goto", "hi.goto"], cwd=d, capture_output=True,
                               text=True, timeout=timeout)
            if r.returncode != 0:
                return Run("error", [], "goto-instrument: " + (r.stderr or r.stdout)[-1500:], time.monotonic() - t0)
            g = "hi.goto"
        else:
            g = "h.goto"
        cmd = ["cbmc", g, "--json-ui", "--unwind", str(unwind), "--unwinding-assertions", "--no-malloc-may-fail",
               "--no-pointer-primitive-check", *UB_FLAGS]
        cmd += ["--z3"] if smt else ["--sat-solver", "cadical"]
        left = max(1.0, timeout - (time.monotonic() - t0))
        try:
            p = subprocess.run(cmd, cwd=d, capture_output=True, text=True, timeout=left)
        except subprocess.TimeoutExpired:
            return Run("timeout", [], f"cbmc timed out after {timeout:g}s", time.monotonic() - t0)
    except subprocess.TimeoutExpired:
        return Run("timeout", [], f"timed out after {timeout:g}s", time.monotonic() - t0)
    finally:
        if not keep:
            shutil.rmtree(d, ignore_errors=True)
    try:
        msgs = json.loads(p.stdout)
    except json.JSONDecodeError:
        return Run("error", [], f"cbmc exited with {p.returncode}: {(p.stderr or p.stdout)[-1500:]}",
                   time.monotonic() - t0)
    props, errors, seen = [], [], False
    for m in msgs:
        if not isinstance(m, dict):
            continue
        if m.get("messageType") == "ERROR":
            errors.append(m.get("messageText", ""))
        if "result" in m:
            seen = True
            for x in m["result"]:
                loc = x.get("sourceLocation", {}) or {}
                props.append((x.get("property") or "", x.get("status"), x.get("description", ""),
                              str(loc.get("line", "")), loc.get("file", "")))
    secs = time.monotonic() - t0
    if errors or not seen:
        return Run("error", props, ("; ".join(errors) or p.stderr or "no result from cbmc")[-1500:], secs)
    return Run("pass" if all(s == "SUCCESS" for _, s, *_ in props) else "fail", props, "", secs,
               "--z3" if smt else "--sat-solver cadical")


def _loop_failures(run: Run, loops: list) -> set:
    """Indices of loops whose invariant (base / step) or assigns checks failed."""
    bad = set()
    for pid, st, desc, line, f in run.props:
        if st != "SUCCESS" and ("loop_invariant" in pid or "loop_assigns" in pid or "loop_step_unwinding" in pid):
            hit = [i for i, lp in enumerate(loops) if str(lp.line) == line and Path(f).name == lp.file.name]
            bad |= set(hit) if hit else set(range(len(loops)))
    return bad


def _decreases_failures(run: Run, loops: list) -> set:
    bad = set()
    for pid, st, desc, line, f in run.props:
        if st != "SUCCESS" and "loop_decreases" in pid:
            hit = [i for i, lp in enumerate(loops) if str(lp.line) == line and Path(f).name == lp.file.name]
            bad |= set(hit) if hit else set(range(len(loops)))
    return bad


def _other_failures(run: Run) -> list:
    return [(pid, desc, line) for pid, st, desc, line, f in run.props
            if st != "SUCCESS" and not any(k in pid for k in ("loop_invariant", "loop_assigns", "loop_decreases",
                                                                 "loop_step_unwinding"))]


# ====================================================================== check A


def _quantified(src: str, srcs) -> bool:
    """Quantifiers with symbolic ranges need the SMT back end (cbmc --z3); otherwise CaDiCaL."""
    return "__CPROVER_forall" in src or "__CPROVER_exists" in src or \
        any("__CPROVER_forall" in Path(p).read_text() for p in srcs)


def _rm(d):
    if not os.environ.get("SEMADAPT_CBMC_KEEP"):
        shutil.rmtree(d, ignore_errors=True)


def _include_dirs(cx, src_dir):
    dirs = [cx.project.root] + sorted({str(p.parent) for p in H._sources(cx.project)})
    return [src_dir] + dirs


def _options(cx) -> dict:
    o = dict(cx.project.cbmc or {})
    return {"timeout": float(o.get("proof_timeout", PROOF_TIMEOUT_S)),
            "budget": float(o.get("proof_budget", PROOF_BUDGET_S)),
            "unwind": max(int(o.get("unwind", cx.N + 3)), cx.N + 3)}


def _harness_a(cx, name, bounded=False):
    fn, m, sig = cx.prog[name], cx.contracts[name], cx.sigs[name]
    b = PBuilder(cx.project, cx.structs, bounded=bounded)
    x = b.make_inputs(fn, "x")
    for p, t in fn.params:
        if isinstance(t, CPtr) and isinstance(t.elem, (CInt, CStruct)):
            b.param_block[p] = _block_of(b, f"x.{p}")
    b.snapshot_and_ghosts()
    b.use(x)
    b.domain(m)
    for rp, _ in sig.params:            # alpha reads only valid memory (unbounded)
        b.ctx.tr(m.alpha[rp], "pre")
        b.side_goals("alpha")
    return b, fn, x


def _block_of(b, rid):
    return b.objs.index(rid) if rid in b.objs else None


def _assemble_a(cx, name, loops, bounded=False, filter_mode=False):
    b, fn, x = _harness_a(cx, name, bounded)
    if loops:
        make_candidates(cx, name, b, loops, x)
    return b, fn, x


def prove_a(cx, name: str, hint=()) -> Proof:
    """Check A of `name` for every input size with a CBMC function contract and loop contracts."""
    t0 = time.monotonic()
    o = _options(cx)
    fn = cx.prog[name]
    try:
        loops = find_loops(cx, name)
        from ..summaries import _called
        for c in sorted(_called(cx.prog, name, set())):
            if c in getattr(cx.prog, "functions", {}) and find_loops(cx, c):
                raise TranslationGap(f"callee {c} has loops (callee contracts are not composed yet)")
        b, fn, x = _assemble_a(cx, name, loops)
        b.quant_ghosts = not loops
        req, ens, assigns = contract_clauses(b, cx, name)
        contract = contract_text(cx, fn, req, ens, assigns)
        b.call(fn, x, "ret")
    except (TranslationGap, TypeError, KeyError, ValueError, AttributeError, IndexError) as e:
        return Proof(False, f"no CBMC contract: {e}")
    incs = lambda d: _include_dirs(cx, d)
    flags = ["--dfcc", "main", "--enforce-contract", name] + (["--apply-loop-contracts"] if loops else [])

    def attempt(filter_mode=False, bounded_b=None):
        d, srcs = instrumented_sources(cx, loops, filter_mode)
        try:
            bb = bounded_b or b
            src = bb.source(srcs, "" if filter_mode else contract).source
            r = run_proof(cx, src, incs(d), [] if filter_mode else flags, o["timeout"], o["unwind"],
                          smt=_quantified(src, srcs))
            if os.environ.get("SEMADAPT_CBMC_DEBUG"):
                import sys
                print(f"[proof {name}] {'filter' if filter_mode else 'proof'} {r.status} {r.seconds:.1f}s {r.solver} "
                      f"keep={[[n for n, _ in lp.keep] for lp in loops]} rank={[lp.rank for lp in loops]} "
                      f"failing={[(pid, line) for pid, st, _, line, _ in r.props if st != 'SUCCESS'][:8]}",
                      file=sys.stderr)
            return r
        finally:
            _rm(d)

    tried = 0
    if loops:
        # 1. bounded filter: drop candidates false at some loop-head visit within the bound
        fb, ffn, fx = _assemble_a(cx, name, loops, bounded=True)
        fb.quant_ghosts = False
        fb.call(ffn, fx, "ret")
        fr = attempt(filter_mode=True, bounded_b=fb)
        tried += 1
        if fr.status in ("pass", "fail"):
            dead = set()
            for pid, st, desc, *_ in fr.props:
                mm = re.match(r"sa_cand (\d+) (\d+)", desc or "")
                if mm and st != "SUCCESS":
                    dead.add((int(mm.group(1)), int(mm.group(2))))
            per_file = {}
            for lp in loops:
                per_file.setdefault(lp.file, []).append(lp)
            for lps in per_file.values():
                for li, lp in enumerate(lps):
                    lp.cands = [c for j, c in enumerate(lp.cands) if (li, j) not in dead]
        # candidates our own prover kept first
        for lp in loops:
            lp.cands.sort(key=lambda c: 0 if c[0] in hint else 1)
            lp.keep = list(lp.cands)
            lp.rank = lp.ranks[0] if lp.ranks else None
    # 2. Houdini on CBMC, staged as in summaries.py: the basic templates first, then (only if the
    # contract is not proved) the bound families (exact sums, overflow bounds) added to the survivors
    run = None
    stages = [lambda c, lp: c[0] not in lp.extra and "__CPROVER_forall" not in c[1],   # SAT-friendly
              lambda c, lp: c[0] not in lp.extra,                                          # + quantified
              lambda c, lp: True]                                                          # + bound families
    admitted = {id(lp): [] for lp in loops}
    for si, stage in enumerate(stages):
        new = {id(lp): [c for c in lp.cands if stage(c, lp) and c not in admitted[id(lp)]] for lp in loops}
        if si > 0 and not any(new.values()):
            continue
        for lp in loops:
            lp.keep = (lp.keep if si > 0 else []) + new[id(lp)]
            admitted[id(lp)] += new[id(lp)]
        run, n = _houdini(loops, attempt, t0, o["budget"])
        tried += n
        if run.status == "pass" or run.status == "fail" and not _other_failures(run) and \
                not _loop_failures(run, loops):
            break
    # 3. termination: other ranking candidates for loops whose decreases failed
    for _ in range(3):
        dbad = _decreases_failures(run, loops) if run.status == "fail" else set()
        if not dbad:
            break
        for li in dbad:
            lp = loops[li]
            rest = lp.ranks[lp.ranks.index(lp.rank) + 1:] if lp.rank in lp.ranks else []
            lp.rank = rest[0] if rest else None
        run = attempt()
        tried += 1
    secs = time.monotonic() - t0
    if run.status != "fail" and run.status != "pass":
        return Proof(False, f"CBMC proof not finished ({run.status}: {run.message[:300]})", seconds=secs)
    if _loop_failures(run, loops):
        return Proof(False, "no inductive loop invariant found on CBMC", seconds=secs)
    other = _other_failures(run)
    if other:
        pid, desc, line = other[0]
        return Proof(False, f"CBMC contract check fails: {desc} ({pid}, line {line})", seconds=secs)
    dbad = _decreases_failures(run, loops)
    terminates = all(lp.rank is not None for lp in loops) and not dbad
    if dbad:      # a failing decreases clause: drop it (termination assumed), the rest still passed
        pass
    inv = {f"{lp.file.name}:{lp.line}": [n for n, _ in lp.keep] for lp in loops}
    detail = ("proved for all input sizes on CBMC (function contract checked with --enforce-contract" +
              (", loop contracts with --apply-loop-contracts" if loops else "") + f", cbmc {run.solver}; " +
              ("invariants: " + "; ".join(f"{k}: {', '.join(v) or 'true'}" for k, v in inv.items()) + "; "
               if loops else "") +
              ("termination proved (decreases: " + ", ".join(f"{lp.rank}" for lp in loops) + ")" if loops and terminates
               else "loop-free" if not loops else "termination assumed (no decreases clause proved)") +
              f"; {tried} CBMC run(s), {secs:.1f}s)")
    return Proof(True, detail, terminates or not loops, inv, secs)


def _step_failures(run: Run, lp) -> list | None:
    """Indices (into lp.keep) of the invariant clauses of loop `lp` whose step check fails; None if
    the step properties cannot be matched to the clauses one to one."""
    steps = []
    for pid, st, desc, line, f in run.props:
        m = re.search(r"loop_invariant_step\.(\d+)$", pid)
        if m and str(lp.line) == line and Path(f).name == lp.file.name:
            steps.append((int(m.group(1)), st))
    steps.sort()
    if len(steps) != max(1, len(lp.keep)):
        return None
    return [j for j, (_, st) in enumerate(steps) if st != "SUCCESS" and j < len(lp.keep)]


def _base_failed(run: Run, lp) -> bool:
    return any("loop_invariant_base" in pid and st != "SUCCESS" and str(lp.line) == line and
               Path(f).name == lp.file.name for pid, st, desc, line, f in run.props)


def _houdini(loops, attempt, t0, budget):
    """Drop the clauses whose step check fails until every loop's invariant is inductive (Houdini);
    a loop whose base check fails, or whose step failures cannot be attributed, is redone greedily
    (one candidate at a time). Returns (last run, number of runs)."""
    n = 0
    while True:
        run = attempt()
        n += 1
        if run.status not in ("pass", "fail") or time.monotonic() - t0 > budget:
            return run, n
        bad = _loop_failures(run, loops)
        if not bad:
            return run, n
        for li in sorted(bad):
            lp = loops[li]
            fs = _step_failures(run, lp)
            if fs and not _base_failed(run, lp):
                lp.keep = [c for j, c in enumerate(lp.keep) if j not in fs]
                continue
            pool, chosen, r = list(lp.keep), [], run
            for c in pool[:GREEDY_MAX]:
                lp.keep = chosen + [c]
                r = attempt()
                n += 1
                if li not in _loop_failures(r, loops):
                    chosen.append(c)
                if time.monotonic() - t0 > budget:
                    break
            if not pool or (lp.keep == chosen and li in _loop_failures(r, loops)):
                return r, n
            lp.keep = chosen


# ====================================================================== check B by summaries


def prove_b(cx, name: str, contract_proved: bool = True) -> Proof:
    """Check B for every input size. A loop-free function: the two-copy harness itself with unbounded
    inputs (the real calls). Otherwise the summary route: both calls replaced by the proved contract
    (`contract_proved`)."""
    t0 = time.monotonic()
    o = _options(cx)
    fn, m, sig = cx.prog[name], cx.contracts[name], cx.sigs[name]
    try:
        direct = not find_loops(cx, name)
    except TranslationGap:
        direct = False
    if not direct and not m.obligations:
        return Proof(False, "summary route: no obligations (and the function has loops)")
    if not direct and not contract_proved:
        return Proof(False, "summary route: the contract is not proved")
    try:
        b = PBuilder(cx.project, cx.structs)
        b.quant_ghosts = False          # Sum values only through the contract / the C and congruence
        xs = [b.make_inputs(fn, p) for p in ("x1", "x2")]
        static_pre(b, fn, ("x1", "x2"))
        b.snapshot_and_ghosts()
        for x in xs:
            b.use(x)
            b.domain(m)
        alphas = []
        for i, x in enumerate(xs):
            b.use(x)
            vals = []
            for rp, _ in sig.params:
                v = b.value(m.alpha[rp], "pre", f"a{i + 1}")
                b.side_assume()
                vals.append(b.bind(v, f"alpha{i + 1}_{rp}"))
            alphas.append(vals)
        same = set()            # sequence pairs equal by alpha: (parts of copy 1, parts of copy 2)
        for a1, a2 in zip(*alphas):
            b.assume(b.ctx.eq(a1, a2))
        for rp, _ in sig.params:
            t = m.alpha[rp]
            if isinstance(t, (dsl.Slice, dsl.SliceMut, dsl.Prefix, dsl.VecView)):
                ps = []
                for x in xs:
                    b.use(x)
                    ps.append(_seq_parts(b.ctx.tr(t, "pre").expr))
                    b.ctx.side = []
                same.add(tuple(ps))
        # congruence of Sum at the Sum terms of both copies (Pre reads after the call go to the
        # snapshot, as in the contract)
        sums = []
        for i, x in enumerate(xs):
            b.use(x)                 # before the call: Sum reads the blocks themselves (= the snapshot)
            b.ctx.sums = []
            for t in _sum_terms(m):
                try:
                    b.ctx.side = []
                    b.ctx.tr(t, None)
                except TranslationGap:
                    pass
            side = " && ".join(f"(!({g}) || ({c}))" for g, c, _ in _dedup(b.ctx.side)) or "1"
            b.ctx.side = []
            sums.append([(tg, s_, e, side) for tg, s_, e in b.ctx.sums])
        for tg1, s1, e1, v1 in sums[0]:
            for tg2, s2, e2, v2 in sums[1]:
                if tg1 != tg2:
                    continue
                if (_seq_parts(s1.expr), _seq_parts(s2.expr)) in same:    # alpha already says s1 = s2
                    b.assume(f"(({e1}) == ({e2}))")
                else:
                    b.assume(f"!(({v1}) && ({v2}) && {b.ctx.eq(s1, s2)}) || (({e1}) == ({e2}))")
        contract = ""
        if not direct:
            req, ens, assigns = contract_clauses(b, cx, name, ("x1", "x2"), only_for_beta=True)
            contract = contract_text(cx, fn, req, ens, assigns)
        rets = []
        for i, x in enumerate(xs):
            b.emit(f"sa_cur = {i + 1};")
            rets.append(b.call(fn, x, f"ret{i + 1}"))
        betas = []
        for i, (x, r) in enumerate(zip(xs, rets)):
            b.use(x, r, pre_live=False)
            vals = [b.value(m.gamma_ret, None, "beta")] + [b.value(t, None, "beta") for t in m.gamma_post.values()]
            b.side_goals("beta")
            betas.append([b.bind(v, f"beta{i + 1}") for v in vals])
        differ = " || ".join(f"!{b.ctx.eq(v1, v2)}" for v1, v2 in zip(*betas)) or "0"
        b.goal("B", differ, "alpha(x1) = alpha(x2) => beta(x1, f(x1)) = beta(x2, f(x2))")
    except (TranslationGap, TypeError, KeyError, ValueError, AttributeError, IndexError) as e:
        return Proof(False, f"{'unbounded B harness' if direct else 'summary route'} on CBMC: {e}")
    d, srcs = instrumented_sources(cx, [], False)
    try:
        src = b.source(srcs, contract).source
        flags = [] if direct else ["--dfcc", "main", "--replace-call-with-contract", name]
        run = run_proof(cx, src, _include_dirs(cx, d), flags, o["timeout"], o["unwind"], smt=_quantified(src, srcs))
    finally:
        _rm(d)
    secs = time.monotonic() - t0
    how = ("the two-copy harness with unbounded inputs (loop-free C)" if direct else
           f"the summary route (both calls replaced by the proved contract, --replace-call-with-contract {name})")
    if run.status == "pass":
        return Proof(True, f"proved for all input sizes on CBMC by {how}, cbmc {run.solver}; {secs:.1f}s", seconds=secs)
    if run.status == "fail":
        pid, desc, line = (_other_failures(run) or [("", "", "")])[0]
        return Proof(False, f"{how} on CBMC: {desc or 'a property fails'}", seconds=secs)
    return Proof(False, f"{how} on CBMC not finished ({run.status}: {run.message[:300]})", seconds=secs)


def _sum_terms(m) -> list:
    out = []
    for o in list(m.obligations) + [m.gamma_ret] + list(m.gamma_post.values()):
        for s in dsl.subterms(o):
            if isinstance(s, dsl.SumOf):
                out.append(s)
    return out


# ====================================================================== fixed trip counts


def constant_trip(node) -> int | None:
    """Trip count of `for (T i = c0; i < c1; i++)` (also <=, ++i, i += 1) with integer literals."""
    if not isinstance(node, c_ast.For) or node.init is None or node.cond is None or node.next is None:
        return None
    init = node.init
    var, c0 = None, None
    if isinstance(init, c_ast.DeclList) and len(init.decls) == 1 and isinstance(init.decls[0].init, c_ast.Constant):
        var, c0 = init.decls[0].name, _lit(init.decls[0].init)
    elif isinstance(init, c_ast.Assignment) and isinstance(init.lvalue, c_ast.ID) and init.op == "=" and \
            isinstance(init.rvalue, c_ast.Constant):
        var, c0 = init.lvalue.name, _lit(init.rvalue)
    c = node.cond
    if var is None or c0 is None or not isinstance(c, c_ast.BinaryOp) or not isinstance(c.left, c_ast.ID) or \
            c.left.name != var or not isinstance(c.right, c_ast.Constant) or c.op not in ("<", "<="):
        return None
    c1 = _lit(c.right)
    nx = node.next
    inc = (isinstance(nx, c_ast.UnaryOp) and nx.op in ("++", "p++") and isinstance(nx.expr, c_ast.ID)
           and nx.expr.name == var) or \
          (isinstance(nx, c_ast.Assignment) and nx.op == "+=" and isinstance(nx.lvalue, c_ast.ID) and
           nx.lvalue.name == var and isinstance(nx.rvalue, c_ast.Constant) and _lit(nx.rvalue) == 1)
    if c1 is None or not inc or _assigned(node.stmt) & {var}:
        return None
    return max(0, c1 - c0 + (1 if c.op == "<=" else 0))


def _lit(c) -> int | None:
    try:
        return int(c.value.rstrip("uUlL"), 0)
    except (ValueError, AttributeError):
        return None


def unwound(cx, names) -> int | None:
    """An unwind bound under which every loop of `names` (and of the functions they call) runs to
    completion, when every such loop has a constant trip count; else None."""
    from ..summaries import _called
    todo = set()
    for n in names:
        todo |= {n} | _called(cx.prog, n, set())
    trips = []
    for n in todo:
        if n not in cx.prog.functions if hasattr(cx.prog, "functions") else False:
            continue
        try:
            body = cx.prog[n].body
        except KeyError:
            continue
        found = []

        class V(c_ast.NodeVisitor):
            def generic_visit(self, node):
                if isinstance(node, (c_ast.For, c_ast.While, c_ast.DoWhile)):
                    found.append(node)
                for c in node:
                    self.visit(c)
        V().visit(body)
        for node in found:
            t = constant_trip(node)
            if t is None:
                return None
            trips.append(t)
    if not trips or max(trips) > MAX_TRIP:
        return None
    return max(trips) + 2


# ====================================================================== integration (checks_cbmc.py)

OB_A = "alpha/beta read only valid memory; obligations hold"


def enabled(project) -> bool:
    o = project.cbmc or {}
    env = os.environ.get("SEMADAPT_CBMC_PROOFS")
    if env is not None:
        return env not in ("0", "", "no")
    return bool(o.get("proofs", True))


def _bounded_pass(f) -> bool:
    return f is not None and f.ok and not f.exhaustive and not f.unsupported and not f.timed_out and \
        not f.vacuous_bound


def _certify(f, how: str):
    f.exhaustive = True
    if hasattr(f, "proved"):
        f.proved = True
    f.detail = how


def _with_unwind(cx, k, rerun):
    """Re-run a W1-core check with `--unwind k` (fixed trip counts: the unwinding assertions decide
    whether every loop finished)."""
    saved = dict(cx.project.cbmc or {})
    cx.project.cbmc = dict(saved, unwind=k)
    try:
        return rerun()
    finally:
        cx.project.cbmc = saved


def _proof_cache(cx) -> dict:
    return cx.project.__dict__.setdefault("_cbmc_proofs", {})


def _key(cx, name):
    from dataclasses import asdict
    c = cx.state.functions[name].contract
    return (name, json.dumps(asdict(c), sort_keys=True, default=str), cx.contracts[name].pretty(), cx.N)


def proved_a(cx, name: str) -> Proof:
    """prove_a, cached per contract (the summary route of B needs it)."""
    cache = _proof_cache(cx)
    k = ("A",) + _key(cx, name)
    if k not in cache:
        # the invariants our own z3 prover kept (same template names), when its summaries ran in this
        # process: tried first
        r = cx.project.__dict__.get("_summary_cache", {})
        hint = tuple(n for v in r.values() if v for n in getattr(v, "invariant", []))
        cache[k] = prove_a(cx, name, hint)
    return cache[k]


def upgrade_a(cx, name: str, findings: list, rerun) -> list:
    """Check A's bounded pass of `name` made exhaustive by (1) a fixed-trip-count unwinding or (2) a
    proof with CBMC contracts; failures leave the bounded verdict (with the reason in the detail)."""
    if not enabled(cx.project):
        return findings
    f = next((x for x in findings if x.check == "A" and x.obligation == OB_A), None)
    if f is None or not f.ok or f.exhaustive or f.unsupported or f.timed_out:
        return findings
    from .checks_cbmc import _inputs_complete, options
    k = unwound(cx, [name])
    if k is not None and k > options(cx.project)["unwind"] and _inputs_complete(cx, name):
        again = _with_unwind(cx, k, rerun)
        g = next((x for x in again if x.check == "A" and x.obligation == OB_A), None)
        if g is not None and g.ok and g.exhaustive:
            g.detail += f" (fixed trip counts: --unwind {k} --unwinding-assertions)"
            return again
    if not _bounded_pass(f):
        return findings
    p = proved_a(cx, name)
    if p.ok:
        _certify(f, p.detail)
    else:
        f.detail += f" (CBMC proof: {p.detail})"
    return findings


def upgrade_b(cx, name: str, f, rerun):
    if not enabled(cx.project) or not f.ok or f.exhaustive:
        return f
    from .checks_cbmc import _inputs_complete, options
    k = unwound(cx, [name])
    if k is not None and k > options(cx.project)["unwind"] and _inputs_complete(cx, name) and \
            not f.unsupported and not f.timed_out:
        # (a loop cut by the unwind bound also makes the bounded check vacuous: rerun it too)
        g = _with_unwind(cx, k, rerun)
        if g.ok and g.exhaustive:
            g.detail += f" (fixed trip counts: --unwind {k} --unwinding-assertions)"
            return g
    if not _bounded_pass(f):
        return f
    pa = proved_a(cx, name)
    cache = _proof_cache(cx)
    key = ("B",) + _key(cx, name)
    if key not in cache:
        cache[key] = prove_b(cx, name, pa.ok)
    p = cache[key]
    if p.ok:
        _certify(f, p.detail + ("; contract: " + pa.detail if "summary route" in p.detail else ""))
    else:
        f.detail += f" ({p.detail})"
    return f

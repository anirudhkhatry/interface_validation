"""CBMC harnesses for checks A and B (and A's edge requirement), docs/cbmc_backend_plan.md.

One C file per obligation. It includes the project's C sources (CBMC preprocesses them: real
headers work), the spec helpers and `sa_rt.h`, and a generated `main`:

    inputs      nondet scalars; a pointer is NULL or a fresh `malloc`'d block of n <= N elements
                (nondet n and contents); a struct's pointer fields point to fresh blocks of their own
    D           __CPROVER_assume(requires), each read of `requires` assumed valid first
    snapshot    a shadow copy of every input block, taken just before the call(s): `Pre(e)` reads it
                through sa_pre(p)
    call(s)     the real C function(s)
    obligation  goals (cover mode) or nothing (assertion mode)

Two modes (`runner.py` runs both):

  cover     `cbmc --cover cover`: every goal `__CPROVER_cover(bad)` asks for an execution reaching
            `bad`; inputs are reported through `__CPROVER_input` (trace.py). Undefined behaviour of the
            C is not excluded here (as assumptions, CBMC's checks make these runs > 100x slower):
            checks_cbmc.py accepts a covered goal after the call as a counterexample only when the
            assertion run finds no undefined behaviour of the C on any input in D.
  assert    goals are only evaluated (their helper loops run); properties are CBMC's own: the
            undefined-behaviour checks and the unwinding assertions (exhaustiveness).

Harness shapes (x = the input copy, n_p the size of p's block, N the bound):

  A   ∃x. |blocks(x)| <= N ∧ D(x) ∧ ¬valid(reads of α(x))                         (goal alpha)
      ∃x. ... ∧ D(x) ∧ r = f(x) defined ∧ ¬valid(reads of β(x, r), Obl(x, r))       (goal beta)
      ∃x. ... ∧ D(x) ∧ r = f(x) defined ∧ ¬Obl_i(x, r)                              (goal obl i)
      ∃x. ... ∧ D(x) ∧ r = f(x) defined                                             (goal reach: non-vacuity)
      assert mode: f(x) has undefined behaviour for some x ∈ D                        (check A, UB)
  B   ∃x1, x2. D(x1) ∧ D(x2) ∧ α(x1) = α(x2) ∧ r_i = f(x_i) defined ∧ β(x1, r1) ≠ β(x2, r2)
  E0  (A at an edge f -> g.p, identity)  ∃x, y. D_f(x) ∧ v = f(x) ∧ D_g(y[p := v]) ∧ β_f(x, v) ≠ α_g(y[p := v])_p
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .. import dsl
from ..types import CFunPtr, CInt, CPtr, CStruct, CVoid
from .translate import BOOL, CVal, Ctx, TranslationGap, c_shape_of_ctype, c_spelling, int_ctype

HERE = Path(__file__).resolve().parent
MAX_PTR_DEPTH = 2          # pointers inside pointed-to structs inside ... (deeper: a gap)
RECORD_MAX = 8             # elements of a target sequence value shown in a counterexample


def spec_header() -> Path:
    full = HERE / "spec_helpers.h"
    return full if full.exists() else HERE / "spec_helpers_min.h"


@dataclass
class Goal:
    key: str                  # 'alpha' | 'beta' | 'obl:<i>' | 'reach' | 'B' | 'edge' | ...
    message: str
    line: int = 0


@dataclass
class Harness:
    source: str               # the C file
    mode: str                 # 'cover' | 'assert'
    goals: list = field(default_factory=list)       # [Goal] (cover mode)
    inputs: dict = field(default_factory=dict)      # input id -> (bits, signed) for decoding
    copies: dict = field(default_factory=dict)      # copy prefix -> (function name, [(param, ctype)])
    exhaustive_inputs: bool = True                  # no input is cut by the size bound N


class Builder:
    def __init__(self, project, structs: dict, mode: str):
        self.project = project
        self.N = project.N
        self.mode = mode
        self.ctx = Ctx(structs)
        self.body: list = []          # str lines, or ("goal", Goal, cond) / ("snapshot",)
        self.objs: list = []          # registry index k -> description
        self.inputs: dict = {}
        self.copies: dict = {}
        self.k = 0
        self.exhaustive_inputs = True

    # ------------------------------------------------------------ emission
    def emit(self, line: str):
        self.body.append(line)

    def fresh(self, base: str) -> str:
        self.k += 1
        return f"sa_{base}_{self.k}"

    def goal(self, key: str, cond: str, message: str):
        if self.mode == "cover":
            self.body.append(("goal", Goal(key, message), cond))
        else:
            self.emit(f"sa_sink ^= (_Bool)({cond});")

    def assume(self, cond: str):
        self.emit(f"__CPROVER_assume({cond});")

    def record(self, rid: str, expr: str, bits: int, signed: bool):
        self.inputs[rid] = (bits, signed)
        self.emit(f'__CPROVER_input("{rid}", ({int_ctype(64, signed)})({expr}));')

    # ------------------------------------------------------------ inputs
    def make_inputs(self, fn, prefix: str, skip=()) -> dict:
        """Nondet arguments of C function `fn` as copy `prefix`; returns {param: (C expr, C type)}."""
        out = {}
        self.copies[prefix] = (fn.name, list(fn.params))
        for name, t in fn.params:
            if name in skip:
                continue
            v = f"{prefix}_{name}"
            if isinstance(t, CInt):
                self.emit(f"{c_spelling(t)} {v};")
                self.record(f"{prefix}.{name}", v, t.bits, t.signed)
            elif isinstance(t, CStruct):
                self.emit(f"{c_spelling(t)} {v};")
                self.fill_struct(v, t, f"{prefix}.{name}", 0)
            elif isinstance(t, CPtr) and isinstance(t.elem, (CInt, CStruct)):
                b = self.block(t.elem, f"{prefix}.{name}", 0)
                self.emit(f"{c_spelling(t)} {v} = {b};")
            else:
                raise TranslationGap(f"parameter {name} of {fn.name}: inputs of type {t} are not generated yet")
            out[name] = (v, t)
        return out

    def fill_struct(self, lv: str, t: CStruct, rid: str, depth: int):
        for f, ft in t.fields:
            if isinstance(ft, CInt):
                self.record(f"{rid}.{f}", f"{lv}.{f}", ft.bits, ft.signed)
            elif isinstance(ft, CStruct):
                self.fill_struct(f"{lv}.{f}", ft, f"{rid}.{f}", depth)
            elif isinstance(ft, CPtr) and isinstance(ft.elem, (CInt, CStruct)):
                # cfront types an array member `T f[k]` as a pointer: only a real pointer member gets
                # a block of its own (an array member is part of the struct, nondet already)
                fl = f"{lv}.{f}"
                self.emit(f"if (__builtin_types_compatible_p(__typeof__({fl}), __typeof__(&({fl})[0]))) {{")
                b = self.block(ft.elem, f'{rid}.{f}', depth + 1)
                # a typed store (an array member makes this dead code, which still type-checks)
                self.emit(f"*(__typeof__(&({fl})[0]) *)&({fl}) = {b};")
                self.emit("}")
            else:
                raise TranslationGap(f"struct field {rid}.{f} of type {ft}")

    def block(self, elem, rid: str, depth: int) -> str:
        """A NULL or fresh block of n <= N elements; returns the C variable holding its pointer."""
        if depth > MAX_PTR_DEPTH:
            raise TranslationGap(f"{rid}: pointers nested deeper than {MAX_PTR_DEPTH}")
        self.exhaustive_inputs = False
        n, null, b = self.fresh("n"), self.fresh("null"), self.fresh("blk")
        ec = c_spelling(elem)
        if ec.startswith("const "):
            ec = ec[len("const "):]
        self.emit(f"size_t {n}; __CPROVER_assume({n} <= {self.N});")
        self.emit(f"_Bool {null};")
        self.record(f"{rid}#null", null, 8, False)
        self.record(f"{rid}#len", n, 64, False)
        self.emit(f"{ec} *{b} = {null} ? 0 : ({ec} *)malloc({n} * sizeof({ec}));")
        self.emit(f"__CPROVER_assume({null} || {b} != 0);")
        k = len(self.objs)
        self.objs.append(rid)
        self.emit(f"sa_obj_{k} = {b}; sa_osz_{k} = {b} ? {n} * sizeof({ec}) : 0;")
        for i in range(self.N):
            if isinstance(elem, CInt):
                self.emit(f"if ({b} && {i} < {n}) "
                          f'__CPROVER_input("{rid}[{i}]", ({int_ctype(64, elem.signed)})({b}[{i}]));')
                self.inputs[f"{rid}[{i}]"] = (elem.bits, elem.signed)
            else:
                self.emit(f"if ({b} && {i} < {n}) {{")
                self.fill_struct(f"{b}[{i}]", elem, f"{rid}[{i}]", depth)
                self.emit("}")
        return b

    # ------------------------------------------------------------ contract pieces
    def use(self, vars: dict, ret=None, pre_live=True):
        self.ctx.vars = {n: v for n, v in vars.items()}
        self.ctx.ret = ret
        self.ctx.pre_live = pre_live

    def side(self):
        seen, out = set(), []
        for g, c, msg in self.ctx.side:
            if (g, c) not in seen:
                seen.add((g, c))
                out.append((g, c, msg))
        self.ctx.side = []
        return out

    def side_assume(self):
        for g, c, _ in self.side():
            self.assume(f"!({g}) || ({c})")

    def side_goals(self, key: str):
        for g, c, msg in self.side():
            self.goal(key, f"({g}) && !({c})", msg)
            self.assume(f"!({g}) || ({c})")

    def domain(self, m: dsl.Adapter):
        """assume D, each clause after its reads are assumed valid (D is read-safe)."""
        self.ctx.side = []
        for p in m.domain:
            c = self.ctx.pred(p, "pre")
            self.side_assume()
            self.assume(c)

    def value(self, t, state, name: str) -> CVal:
        """Translate a term into a fresh variable (its validity side conditions stay in ctx.side)."""
        v = self.ctx.tr(t, state)
        if v.shape == ("lit",):
            v = self.ctx.concrete(v)
        return v

    def bind(self, v: CVal, name: str) -> CVal:
        if v.shape[0] == "ptr":
            raise TranslationGap("pointer-valued target value")
        var = self.fresh(name)
        self.emit(f"{self.ctx.cname(v.shape)} {var} = {v.expr};")
        return CVal(var, v.shape)

    def call(self, fn, args: dict, name: str):
        ret = None
        argl = ", ".join(args[p][0] for p, _ in fn.params)
        if isinstance(fn.ret, CVoid):
            self.emit(f"{fn.name}({argl});")
        else:
            var = self.fresh(name)
            self.emit(f"{c_spelling(fn.ret)} {var} = {fn.name}({argl});")
            ret = (var, fn.ret)
        return ret

    def record_value(self, v: CVal, rid: str):
        """Report a target value (for the counterexample): scalars and sequences (first elements)."""
        if self.mode != "cover":
            return
        s = v.shape
        if s[0] == "int" and s[1] <= 64:
            self.record(rid, v.expr, s[1], s[2])
        elif s == BOOL:
            self.record(rid, f"(_Bool)({v.expr})", 8, False)
        elif s[0] == "seq":
            self.record(f"{rid}#len", f"({v.expr}).len", 64, False)
            for i in range(RECORD_MAX):
                self.inputs[f"{rid}[{i}]"] = (s[1], s[2])
                self.emit(f"if (({v.expr}).len > {i}) "
                          f'__CPROVER_input("{rid}[{i}]", ({int_ctype(64, s[2])})(({v.expr}).p[{i}]));')
        elif s[0] == "opt":
            self.record(f"{rid}#some", f"({v.expr}).some", 8, False)
            if s[1] is not None:
                self.record_value(CVal(f"({v.expr}).val", s[1]), f"{rid}.val")
        elif s[0] == "res":
            self.record(f"{rid}#ok", f"({v.expr}).ok", 8, False)
            for i, f in ((1, "okv"), (2, "errv")):
                if s[i] is not None:
                    self.record_value(CVal(f"({v.expr}).{f}", s[i]), f"{rid}.{f}")
        elif s[0] == "tup":
            for i, x in enumerate(s[1]):
                self.record_value(CVal(f"({v.expr}).f{i}", x), f"{rid}.{i}")
        elif s[0] == "rstruct":
            st = self.ctx.structs[s[1]]
            for f, _ in st.fields:
                self.record_value(CVal(f"({v.expr}).{f}", self.ctx.field_shape(st, f)), f"{rid}.{f}")

    # ------------------------------------------------------------ assembly
    def source(self, sources: list) -> Harness:
        # NDEBUG: the C's assert() is a no-op, as in the cfront interpreter (an NDEBUG build; a failed
        # assert would otherwise be reported as undefined behaviour, which an abort is not).
        # <ctype.h>: prototypes for sources that call isdigit & co. without including it; CBMC binds
        # an implicit `int isdigit()` to its library model with an *unbound* parameter (W2-diff, jccc).
        # __NO_CTYPE: glibc's isdigit & co. are then functions (CBMC's library models), not macros
        # over `__ctype_b_loc()`, which has no body in CBMC.
        head = ["/* generated by semadapt/cbmc/harness.py */", "#ifndef NDEBUG", "#define NDEBUG", "#endif",
                "#include <assert.h>", "#define __NO_CTYPE 1", "#include <ctype.h>",
                "#include <stdint.h>", "#include <stdbool.h>", "#include <stddef.h>", "#include <stdlib.h>",
                "#include <string.h>", "#include <limits.h>"]
        head.append(f'#include "{HERE / "sa_builtins.h"}"')
        head += [f'#include "{Path(s).resolve()}"' for s in sources]
        head += [f'#include "{spec_header()}"', f'#include "{HERE / "sa_rt.h"}"']
        head += [d for d in self.ctx.types.values() if d]
        head.append("static _Bool sa_sink;")
        for k in range(len(self.objs)):
            head.append(f"static void *sa_obj_{k}; static size_t sa_osz_{k}; static void *sa_sh_{k};")
        head.append("static const void *sa_pre(const void *p) {")
        for k in range(len(self.objs)):
            head.append(f"    if (sa_sh_{k} && __CPROVER_same_object(p, sa_obj_{k})) "
                        f"return (const char *)sa_sh_{k} + __CPROVER_POINTER_OFFSET(p);")
        head.append("    return p;\n}")
        head += [d for d in self.ctx.funcs.values() if d]
        head.append("int main(void) {")
        # CBMC 6.7 runs the static initializers in *name* order: `high_cutoff = max_cardinality -
        # low_cutoff` reads both before they are set (0). Re-run the initializers that name other
        # identifiers, in source order (W2-diff, roaring-bitmap).
        prog = getattr(self.project, "program", None)
        for name, init in (getattr(prog, "derived_consts", None) or {}).items():
            t = prog.consts[name][1]
            head.append(f"    *({c_spelling(t)} *)&{name} = ({c_spelling(t)})({init});")
        lines = list("\n".join(head).split("\n"))
        goals = []
        for item in self.body:
            if isinstance(item, tuple) and item[0] == "goal":
                g = item[1]
                lines.append(f"    __CPROVER_cover({item[2]});")
                g.line = len(lines)
                goals.append(g)
            elif isinstance(item, tuple) and item[0] == "snapshot":
                if self.ctx.uses_pre:
                    for k in range(len(self.objs)):
                        lines.append(f"    sa_sh_{k} = sa_obj_{k} ? sa_rt_copy(sa_obj_{k}, sa_osz_{k}) : 0;")
            else:
                lines.append("    " + item)
        lines += ["    return 0;", "}", ""]
        return Harness("\n".join(lines), self.mode, goals, self.inputs, self.copies, self.exhaustive_inputs)


# C standard / POSIX header names a project directory must not shadow when it becomes an -I directory
SYSTEM_HEADERS = frozenset(h + ".h" for h in (
    "assert ctype errno float limits locale math setjmp signal stdarg stddef stdint stdio stdlib string "
    "time wchar wctype stdbool inttypes iso646 complex fenv tgmath stdalign stdatomic stdnoreturn threads "
    "uchar unistd fcntl strings memory alloca malloc pthread sched").split())


def include_dirs(project) -> list:
    """`-I` directories of a harness: the project root, the directories of the sources, then every
    other directory under the root (as W1-decls does), except directories holding a header named
    like a system header (`utf/string.h` would shadow `<string.h>`). The cfront front end drops
    `#include` lines and reads the `sources` only; a harness includes the sources verbatim, so their
    own includes must resolve: libutf's slice keeps `#include "../../include/utf.h"` from its
    original place `src/utf8/` and `utf.h` includes `<utf/string.h>` (W2-diff)."""
    root = Path(project.root).resolve()
    dirs = [root]
    for s in _sources(project):
        d = Path(s).resolve().parent
        if d not in dirs:
            dirs.append(d)
    skip = ("reference", "rust_interface", "__pycache__")
    for d in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda d: (len(d.parts), str(d))):
        rel = d.relative_to(root).parts
        if d in dirs or any(x.startswith(".") or x in skip for x in rel):
            continue
        if any(f.name in SYSTEM_HEADERS for f in d.iterdir() if f.is_file()):
            continue
        dirs.append(d)
    return dirs


def _sources(project) -> list:
    import json
    spec = json.loads((Path(project.root) / "migration.json").read_text())
    files = spec.get("sources") or sorted(p.name for p in Path(project.root).glob("*.c"))
    return [Path(project.root) / f for f in files]


# ---------------------------------------------------------------- check A


def harness_a(project, cx, name: str, mode: str) -> Harness:
    """Check A for one function: alpha reads, UB (assert mode), beta reads, obligations, reach."""
    fn, m, sig = cx.prog[name], cx.contracts[name], cx.sigs[name]
    b = Builder(project, cx.structs, mode)
    x = b.make_inputs(fn, "x")
    b.use(x)
    b.domain(m)
    b.goal("reach_pre", "1", "requires admits an input within the bound")
    if mode == "cover":
        for rp, _ in sig.params:
            b.ctx.tr(m.alpha[rp], "pre")
            b.side_goals("alpha")
    b.body.append(("snapshot",))
    ret = b.call(fn, x, "ret")
    b.goal("reach", "1", "requires admits a defined execution within the bound")
    b.use(x, ret, pre_live=False)
    b.ctx.tr(m.gamma_ret, None)
    for t in m.gamma_post.values():
        b.ctx.tr(t, None)
    obls = [b.ctx.pred(o, None) for o in m.obligations]
    b.side_goals("beta")
    for i, (o, c) in enumerate(zip(m.obligations, obls)):
        b.goal(f"obl:{i}", f"!({c})", dsl.pretty(o))
    return b.source(_sources(project))


# ---------------------------------------------------------------- check B


def harness_b(project, cx, name: str, mode: str) -> Harness:
    """Check B: two copies with equal alpha, defined runs, different beta."""
    fn, m, sig = cx.prog[name], cx.contracts[name], cx.sigs[name]
    b = Builder(project, cx.structs, mode)
    xs = [b.make_inputs(fn, p) for p in ("x1", "x2")]
    alphas = []
    for x in xs:
        b.use(x)
        b.domain(m)
    for i, x in enumerate(xs):
        b.use(x)
        vals = []
        for rp, _ in sig.params:
            v = b.value(m.alpha[rp], "pre", f"a{i + 1}")
            b.side_assume()
            vals.append(b.bind(v, f"alpha{i + 1}_{rp}"))
        alphas.append(vals)
    for rp, a1, a2 in zip([p for p, _ in sig.params], *alphas):
        b.assume(b.ctx.eq(a1, a2))
        b.record_value(a1, f"alpha.{rp}")
    b.body.append(("snapshot",))
    rets = [b.call(fn, x, f"ret{i + 1}") for i, x in enumerate(xs)]
    betas = []
    for i, (x, r) in enumerate(zip(xs, rets)):
        b.use(x, r, pre_live=False)
        vals = [b.value(m.gamma_ret, None, "beta")] + [b.value(t, None, "beta") for t in m.gamma_post.values()]
        b.side_assume()
        vals = [b.bind(v, f"beta{i + 1}") for v in vals]
        for j, v in enumerate(vals):
            b.record_value(v, f"beta{i + 1}.{'ret' if j == 0 else list(m.gamma_post)[j - 1]}")
        betas.append(vals)
    b.goal("reach", "1", "requires admits two defined executions with equal alpha")
    differ = " || ".join(f"!{b.ctx.eq(v1, v2)}" for v1, v2 in zip(*betas)) or "0"
    b.goal("B", differ, "alpha(x1) = alpha(x2) => beta(x1, f(x1)) = beta(x2, f(x2))")
    return b.source(_sources(project))


# ---------------------------------------------------------------- check A at an edge


def harness_edge(project, cx, e, rp: str, mode: str) -> Harness:
    """Identity at a data-flow edge f -> g.p: beta_f(v) == alpha_g(...v...)_rp for every v = f(x)."""
    f, g = cx.prog[e.producer], cx.prog[e.consumer]
    mf, mg = cx.contracts[e.producer], cx.contracts[e.consumer]
    b = Builder(project, cx.structs, mode)
    x = b.make_inputs(f, "x")
    b.use(x)
    b.domain(mf)
    b.body.append(("snapshot",))
    ret = b.call(f, x, "v")
    if ret is None or dict(g.params)[e.param] != f.ret:
        raise TranslationGap(f"{e.producer} returns {f.ret}, {e.consumer}.{e.param} is "
                             f"{dict(g.params)[e.param]}: the value is not passed unchanged")
    y = b.make_inputs(g, "y", skip=(e.param,))
    y[e.param] = ret
    b.use(y)
    b.domain(mg)
    a = b.value(mg.alpha[rp], "pre", "alpha")
    b.side_assume()
    a = b.bind(a, "alpha_g")
    b.use(x, ret, pre_live=False)
    bf = b.value(mf.gamma_ret, None, "beta")
    b.side_assume()
    bf = b.bind(bf, "beta_f")
    b.goal("reach", "1", "the producer has a defined execution the consumer accepts")
    b.record_value(bf, f"beta_{e.producer}(v)")
    b.record_value(a, f"alpha_{e.consumer}(v)")
    b.goal("edge", f"!{b.ctx.eq(bf, a)}", "producer output is directly the consumer input (identity adapter)")
    return b.source(_sources(project))

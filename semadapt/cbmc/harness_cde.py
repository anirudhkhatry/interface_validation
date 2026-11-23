"""CBMC harnesses for checks C, D (entry and cut) and E (docs/cbmc_backend_plan.md, W2-checks).

Same conventions as harness.py (inputs, read-safe `requires`, cover / assert modes, `__CPROVER_input`
records); the shapes, with v_i = f(x_i) a defined producer execution, y(v) the consumer's C inputs
built from the flow binding (`flows.py`) and y° the consumer's other inputs (fresh, *shared* by both
copies):

  C / eq. (3) / fan-in   (harness_pairs; f1 = f2 for C and eq. (3))
        ∃x1, x2, y°. D_f1(x1) ∧ D_f2(x2) ∧ D_g(y(v1)) ∧ D_g(y(v2)) ∧ β_f1(v1) = β_f2(v2)
                     ∧ α_g(y(v1)) ≠ α_g(y(v2))
  E / eq. (2)  (harness_conv; one goal per conversion c_i)
        ∃x, y°. D_f(x) ∧ D_g(y(v)) ∧ c_i(β_f(v)) ≠ α_g(y(v))
  D-entry      (harness_d_entry)
        ∃x1, x2. D(x1) ∧ D(x2) ∧ s(x1) = s(x2) ∧ β_E(x1, E(x1)) = β_E(x2, E(x2)) ∧ ¬ObsEq(...)
  D-cut        (harness_cut)  the entry point / client E runs twice on the same input x, the second
        time with one execution of the cut call site of f replaced by another transition of f
        (`callee__sa_cut`, selected by the call site and a nondet occurrence j common to both runs):
        ∃x, j. D_E(x) ∧ run1 reaches occurrence j of the site with transition t1 = (a1 → v1)
                 ∧ run2 the same occurrence with t2 ∧ β_f(t1) = β_f(t2) ∧ ¬ObsEq(run1, run2)
        t2 without effects (f takes and returns no pointers): f on fresh arguments y ∈ D_f.
        t2 with effects: the caller's pointers, fresh scalars; a const pointee is a fresh object of
        the same size; a non-const pointee is havocked in place, and every cell f leaves unchanged
        must hold the caller's value (∀i. post[i] = P[i] ⇒ P[i] = A[i]): every such run is one of the
        z3 back end's hybrid transitions (cells f writes keep f's value, all others the caller's).
"""
from __future__ import annotations

import os
from pathlib import Path

from pycparser import c_ast

from .. import dsl
from ..cfront import arith_conv, has_pointer_fields, promote
from ..types import CFunPtr, CInt, CPtr, CStruct, CVoid, leaf_paths
from .harness import HERE, Builder, Harness, _sources, spec_header
from .translate import CVal, Ctx, TranslationGap, c_shape_of_ctype, c_spelling, int_ctype

DUP = r"""
/* deep copy of a sequence's storage (the whole object, so a view into it keeps its offset) */
static const void *sa_cde_dup(const void *p, size_t bytes) {
    if (bytes == 0 || p == 0) return p;
    size_t off = __CPROVER_POINTER_OFFSET(p);
    char *c = (char *)sa_rt_copy((const char *)p - off, __CPROVER_OBJECT_SIZE(p));
    return c + off;
}"""


class ECtx(Ctx):
    """Ctx with Rust-valued variables (`v` of a conversion): rvars name -> CVal, rtypes name -> type."""

    def __init__(self, structs):
        super().__init__(structs)
        self.rvars: dict = {}
        self.rtypes: dict = {}

    def tr(self, t, state=None):
        if isinstance(t, dsl.Var) and t.name in self.rvars:
            return self.rvars[t.name]
        return super().tr(t, state)

    def type_of(self, t):
        if not self.rtypes:
            return super().type_of(t)
        from ..types import TAny
        csig = dsl.CSig("harness", [(n, ct) for n, (_, ct) in self.vars.items()] + list(self.rtypes.items()),
                        self.ret[1] if self.ret is not None else CVoid())
        tc = dsl.TypeChecker(csig, self.structs)
        for mode in ("alpha", "state", "gamma"):
            try:
                return tc.check(t, mode)
            except dsl.AdapterTypeError:
                continue
        return TAny()


class CDEBuilder(Builder):
    def __init__(self, project, structs, mode):
        super().__init__(project, structs, mode)
        self.ctx = ECtx(structs)
        self.globals: list = []        # file-scope declarations (after the generated types)
        self.wrappers: list = []       # function definitions (after the helpers, before main)
        self.nslots = 0                # dynamic pre-state slots (D-cut transitions)
        self.replace: dict = {}        # source path -> text inlined instead of #include
        self.include_dirs: list = []

    # ------------------------------------------------------------ pieces
    def block_index(self, rid: str) -> int:
        return self.objs.index(rid)

    def dup(self, v: CVal) -> CVal:
        """A deep copy of a target value (sequence storage copied): it survives later C writes."""
        s = v.shape
        k = s[0]
        cx = self.ctx
        if k in ("int", "bool", "ext", "lit", "unit", "range", "cstruct"):
            return v
        if k == "seq":
            et = int_ctype(s[1], s[2])
            return self._fn(f"sa_dup_{cx.mangle(s)}", s, [v], lambda: (
                f"{cx.cname(s)} r = a0; r.p = (const {et} *)sa_cde_dup(a0.p, a0.len * sizeof({et})); return r;"))
        if k == "opt":
            if s[1] is None:
                return v
            return self._fn(f"sa_dup_{cx.mangle(s)}", s, [v], lambda: (
                f"{cx.cname(s)} r = a0; if (a0.some) r.val = {self.dup(CVal('a0.val', s[1])).expr}; return r;"))
        if k == "res":
            def body():
                out = [f"{cx.cname(s)} r = a0;"]
                if s[1] is not None:
                    out.append(f"if (a0.ok) r.okv = {self.dup(CVal('a0.okv', s[1])).expr};")
                if s[2] is not None:
                    out.append(f"if (!a0.ok) r.errv = {self.dup(CVal('a0.errv', s[2])).expr};")
                return " ".join(out) + " return r;"
            return self._fn(f"sa_dup_{cx.mangle(s)}", s, [v], body)
        if k == "tup":
            return self._fn(f"sa_dup_{cx.mangle(s)}", s, [v], lambda: (
                f"{cx.cname(s)} r = a0; " + " ".join(f"r.f{i} = {self.dup(CVal(f'a0.f{i}', x)).expr};"
                                                    for i, x in enumerate(s[1])) + " return r;"))
        if k == "rstruct":
            st = cx.structs[s[1]]
            return self._fn(f"sa_dup_{cx.mangle(s)}", s, [v], lambda: (
                f"{cx.cname(s)} r = a0; " + " ".join(
                    f"r.{f} = {self.dup(CVal(f'a0.{f}', cx.field_shape(st, f))).expr};" for f, _ in st.fields)
                + " return r;"))
        raise TranslationGap(f"cannot copy a target value of shape {k}")

    def _fn(self, name, ret_shape, args, body):
        """ctx.call_fn, but the body (and the helpers it calls) is rendered before this helper is
        registered, so every helper is defined before its first use (struct-valued helpers cannot be
        implicitly declared)."""
        cx = self.ctx
        if name not in cx.funcs:
            text = body()
            ps = ", ".join(f"{cx.cname(x.shape)} a{i}" for i, x in enumerate(args))
            cx.funcs[name] = f"static {cx.cname(ret_shape)} {name}({ps}) {{ {text} }}"
        return CVal(f"{name}({', '.join(x.expr for x in args)})", ret_shape)

    def global_value(self, v: CVal, name: str) -> CVal:
        """Store a (deep-copied) target value in a file-scope variable."""
        if v.shape == ("lit",):
            v = self.ctx.concrete(v)
        if v.shape[0] == "ptr":
            raise TranslationGap("pointer-valued target value")
        g = f"sa_g_{name}"
        self.globals.append(("value", g, v.shape))
        self.emit(f"{g} = {self.dup(v).expr};")
        return CVal(g, v.shape)

    def record_c(self, rid: str, expr: str, t):
        """Report a C value (observations) for the counterexample: integers and struct leaves."""
        if self.mode != "cover":
            return
        if isinstance(t, CInt):
            self.record(rid, expr, t.bits, t.signed)
        elif isinstance(t, CStruct):
            for f, ft in t.fields:
                self.record_c(f"{rid}.{f}", f"({expr}).{f}", ft)

    def in_function(self, build) -> list:
        """Lines emitted by `build()` (for a wrapper body) instead of main's body."""
        saved, self.body = self.body, []
        try:
            build()
            lines = self.body
        finally:
            self.body = saved
        for x in lines:
            if not isinstance(x, str):
                raise TranslationGap("internal: a goal inside a wrapper")
        return lines

    # ------------------------------------------------------------ assembly
    def source(self, sources: list) -> Harness:
        head = ["/* generated by semadapt/cbmc/harness_cde.py */",
                "#include <stdint.h>", "#include <stdbool.h>", "#include <stddef.h>", "#include <stdlib.h>",
                "#include <string.h>", "#include <limits.h>"]
        head.append(f'#include "{HERE / "sa_builtins.h"}"')
        for s in sources:
            p = str(Path(s).resolve())
            if p in self.replace:
                head.append(f'#line 1 "{p}"')
                head.append(self.replace[p])
                head.append('#line __SA_RESUME__ "harness.c"')      # numbered below
            else:
                head.append(f'#include "{p}"')
        head += [f'#include "{spec_header()}"', f'#include "{HERE / "sa_rt.h"}"']
        # the types may grow while the globals / wrappers are rendered: render those first
        glob = []
        for g in self.globals:
            if isinstance(g, tuple):
                glob.append(f"static {self.ctx.cname(g[2])} {g[1]};")
            else:
                glob.append(g)
        head += [d for d in self.ctx.types.values() if d]
        head.append("static _Bool sa_sink;")
        for k in range(len(self.objs)):
            head.append(f"static void *sa_obj_{k}; static size_t sa_osz_{k}; static void *sa_sh_{k};")
        for j in range(self.nslots):
            head.append(f"static void *sa_dobj_{j}; static void *sa_dsh_{j};")
        head.append("static const void *sa_pre(const void *p) {")
        for j in range(self.nslots):
            head.append(f"    if (sa_dsh_{j} && __CPROVER_same_object(p, sa_dobj_{j})) "
                        f"return (const char *)sa_dsh_{j} + __CPROVER_POINTER_OFFSET(p);")
        for k in range(len(self.objs)):
            head.append(f"    if (sa_sh_{k} && __CPROVER_same_object(p, sa_obj_{k})) "
                        f"return (const char *)sa_sh_{k} + __CPROVER_POINTER_OFFSET(p);")
        head.append("    return p;\n}")
        head.append(DUP)
        head += glob
        head += [d for d in self.ctx.funcs.values() if d]
        head += self.wrappers
        head.append("int main(void) {")
        lines = list("\n".join(head).split("\n"))
        # after an inlined source, the harness's own line numbers resume (goals are found by line)
        lines = [f'#line {i + 2} "harness.c"' if l == '#line __SA_RESUME__ "harness.c"' else l
                 for i, l in enumerate(lines)]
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
        # the wrappers / globals may have added types after `head` was joined: re-render if so
        h = Harness("\n".join(lines), self.mode, goals, self.inputs, self.copies, self.exhaustive_inputs)
        h.include_dirs = list(self.include_dirs)
        return h


def _finish(b: CDEBuilder, project) -> Harness:
    """Assemble twice if rendering globals / wrappers registered new types (stable second time)."""
    n = (len(b.ctx.types), len(b.ctx.funcs))
    h = b.source(_sources(project))
    if (len(b.ctx.types), len(b.ctx.funcs)) != n:
        h = b.source(_sources(project))
    return h


# ---------------------------------------------------------------- consumer inputs from a flow binding


def _assign(b: CDEBuilder, qt, expr: str, t, what: str):
    """A fresh variable of the consumer's C type qt holding `expr` (of C type t)."""
    if isinstance(qt, CInt) and isinstance(t, CInt):
        v = b.fresh("y")
        b.emit(f"{c_spelling(qt)} {v} = ({c_spelling(qt)})({expr});")
        return v
    if isinstance(qt, CPtr) and isinstance(t, CPtr):
        if isinstance(qt.elem, CVoid) or isinstance(t.elem, CVoid):
            raise TranslationGap(f"flow of a void pointer into {what}")
        v = b.fresh("y")
        b.emit(f"{c_spelling(qt)} {v} = ({c_spelling(qt)})({expr});")
        return v
    if isinstance(qt, CStruct) and isinstance(t, CStruct) and qt.name == t.name:
        v = b.fresh("y")
        b.emit(f"{c_spelling(qt)} {v} = {expr};")
        return v
    raise TranslationGap(f"flow of a {t} value into {what} of type {qt}")


def _bind_expr(b, bd, x, ret, f):
    """(C expression, C type) of a scalar binding (ret, ret_field, deref, arg, const, op)."""
    k = bd[0]
    if k == "ret":
        if ret is None:
            raise TranslationGap(f"{f.name} returns nothing")
        return ret
    if k == "ret_field":
        if ret is None or not isinstance(ret[1], CStruct):
            raise TranslationGap(f"field of {f.name}'s result")
        t, e = ret[1], f"({ret[0]})"
        for fld in bd[1]:
            if not isinstance(t, CStruct):
                raise TranslationGap(f"field path {bd[1]}")
            e, t = f"{e}.{fld}", t.field(fld)
        return e, t
    if k == "deref":
        pe, pt = x[bd[1]]
        if not isinstance(pt, CPtr) or not isinstance(pt.elem, (CInt, CStruct)):
            raise TranslationGap(f"object written through {bd[1]}")
        b.assume(f"sa_rt_valid({pe}, 1, sizeof(*({pe})))")
        e, t = f"(*({pe}))", pt.elem
        for fld in bd[2]:
            if not isinstance(t, CStruct):
                raise TranslationGap(f"field path {bd[2]}")
            e, t = f"{e}.{fld}", t.field(fld)
        return e, t
    if k == "arg":
        return x[bd[1]]
    if k == "const":
        return f"((int32_t){int(bd[1])})", CInt(32, True)
    if k == "op":
        (ea, ta), (eb, tb) = _bind_expr(b, bd[2], x, ret, f), _bind_expr(b, bd[3], x, ret, f)
        if not isinstance(ta, CInt) or not isinstance(tb, CInt):
            raise TranslationGap("arithmetic on non-integers in a flow")
        t = arith_conv(promote(CInt(ta.bits, ta.signed)), promote(CInt(tb.bits, tb.signed)))
        ut, rt = int_ctype(t.bits, False), int_ctype(t.bits, t.signed)
        return f"(({rt})(({ut})({ea}) {bd[1]} ({ut})({eb})))", CInt(t.bits, t.signed)
    raise TranslationGap(f"flow binding {bd}")


def bind_consumer(b: CDEBuilder, s, g, x: dict, ret, f) -> dict:
    """{consumer C param: (C expr, C type)} for the bound parameters of site `s`
    (conversions.consumer_inputs on the harness: the producer's real result and memory)."""
    out = {}
    for q, bd in s.binding.items():
        qt = dict(g.params)[q]
        what = f"{g.name}.{q}"
        if bd[0] == "ret_ref":
            if ret is None or not isinstance(qt, CPtr) or not isinstance(qt.elem, (CInt, CStruct)):
                raise TranslationGap(f"flow of {f.name}'s result into {what}")
            cell = b.fresh("cell")
            et = c_spelling(qt.elem)
            et = et[len("const "):] if et.startswith("const ") else et
            if isinstance(qt.elem, CInt) and isinstance(ret[1], CInt):
                b.emit(f"{et} {cell} = ({et})({ret[0]});")
            elif isinstance(qt.elem, CStruct) and isinstance(ret[1], CStruct) and qt.elem.name == ret[1].name:
                b.emit(f"{et} {cell} = {ret[0]};")
            else:
                raise TranslationGap(f"flow of {f.name}'s result into {what}")
            out[q] = (f"&{cell}", qt)
            continue
        if bd[0] == "arg" and isinstance(qt, CPtr) and not isinstance(x[bd[1]][1], CPtr):
            raise TranslationGap(f"flow of {bd[1]} into {what}")
        e, t = _bind_expr(b, bd, x, ret, f)
        out[q] = (_assign(b, qt, e, t, what), qt)
    return out


def _flow_term(m, s):
    return m.gamma_ret if s.out is None else m.gamma_post[s.out]


def _producer_run(b: CDEBuilder, cx, s, prefix: str):
    f = cx.prog[s.producer]
    x = b.make_inputs(f, prefix)
    return f, x


# ---------------------------------------------------------------- C, eq. (3), fan-in


def harness_pairs(project, cx, s1, s2, mode: str) -> Harness:
    """Two producer runs feeding one consumer parameter (shared other consumer inputs):
    beta_f1(v1) = beta_f2(v2) ∧ D_g(y1) ∧ D_g(y2) ∧ alpha_g(y1) != alpha_g(y2)."""
    g = cx.prog[s1.consumer]
    mg = cx.contracts[s1.consumer]
    if set(s1.binding) != set(s2.binding):
        raise TranslationGap("the two flows bind different consumer parameters")
    b = CDEBuilder(project, cx.structs, mode)
    f1, x1 = _producer_run(b, cx, s1, "x1")
    f2, x2 = _producer_run(b, cx, s2, "x2")
    y = b.make_inputs(g, "y", skip=set(s1.binding))
    for f, x, s in ((f1, x1, s1), (f2, x2, s2)):
        b.use(x)
        b.domain(cx.contracts[s.producer])
    b.body.append(("snapshot",))
    r1 = b.call(f1, x1, "v1")
    r2 = b.call(f2, x2, "v2")
    alphas, betas = [], []
    for i, (f, x, r, s) in enumerate(((f1, x1, r1, s1), (f2, x2, r2, s2))):
        yi = {**y, **bind_consumer(b, s, g, x, r, f)}
        b.use(yi)
        b.domain(mg)
        a = b.value(mg.alpha[s.rparam], "pre", "alpha")
        b.side_assume()
        alphas.append(b.bind(a, f"alpha{i + 1}"))
    for i, (f, x, r, s) in enumerate(((f1, x1, r1, s1), (f2, x2, r2, s2))):
        b.use(x, r, pre_live=False)
        v = b.value(_flow_term(cx.contracts[s.producer], s), None, "beta")
        b.side_assume()
        betas.append(b.bind(v, f"beta{i + 1}"))
    b.goal("reach", "1", "both producers have defined executions the consumer accepts")
    for i in range(2):
        b.record_value(betas[i], f"beta{i + 1}")
        b.record_value(alphas[i], f"alpha{i + 1}")
    b.goal("pair", f"{b.ctx.eq(betas[0], betas[1])} && !{b.ctx.eq(alphas[0], alphas[1])}",
           "equal producer values the consumer's mapping distinguishes")
    return _finish(b, project)


# ---------------------------------------------------------------- E, eq. (2)


def harness_conv(project, cx, s, terms: list, have_t, mode: str):
    """eq. (2) for each conversion term: goal `conv:<i>` is c_i(beta_f(v)) != alpha_g(y(v)).
    Returns (harness, {i: gap message}) — a term the translator cannot render gets no goal."""
    f, g = cx.prog[s.producer], cx.prog[s.consumer]
    mf, mg = cx.contracts[s.producer], cx.contracts[s.consumer]
    b = CDEBuilder(project, cx.structs, mode)
    x = b.make_inputs(f, "x")
    y = b.make_inputs(g, "y", skip=set(s.binding))
    b.use(x)
    b.domain(mf)
    b.body.append(("snapshot",))
    r = b.call(f, x, "v")
    yb = {**y, **bind_consumer(b, s, g, x, r, f)}
    b.use(yb)
    b.domain(mg)
    a = b.value(mg.alpha[s.rparam], "pre", "alpha")
    b.side_assume()
    a = b.bind(a, "alpha_g")
    b.use(x, r, pre_live=False)
    beta = b.value(_flow_term(mf, s), None, "beta")
    b.side_assume()
    beta = b.bind(beta, "beta_f")
    b.goal("reach", "1", "the producer has a defined execution the consumer accepts")
    b.record_value(beta, "beta_f(v)")
    b.record_value(a, "alpha_g(v)")
    gaps = {}
    b.ctx.rvars = {"v": beta}
    b.ctx.rtypes = {"v": have_t}
    for i, term in enumerate(terms):
        mark = len(b.body)
        try:
            b.ctx.side = []
            cv = b.ctx.tr(term, None)
            if b.ctx.side:
                raise TranslationGap("the conversion has side conditions (Unwrap, ...)")
            cv = b.bind(b.ctx.concrete(cv), f"conv{i}")
            cond = f"!{b.ctx.eq(cv, a)}"
        except TranslationGap as e:
            del b.body[mark:]
            gaps[i] = str(e)
            continue
        b.record_value(cv, f"c{i}(beta_f(v))")
        b.goal(f"conv:{i}", cond, f"c(beta_f(v)) = alpha_g(v) for {dsl.pretty(term)}")
    b.ctx.rvars, b.ctx.rtypes = {}, {}
    return _finish(b, project), gaps


# ---------------------------------------------------------------- D: observations


def _obs_kinds(cx, fn, obs):
    """[(o, kind, C type)]: 'ret' or a pointer parameter whose pointee cells are compared."""
    out = []
    params = dict(fn.params)
    for o in obs:
        if o == "ret":
            if isinstance(fn.ret, CVoid):
                continue
            if isinstance(fn.ret, CInt) or (isinstance(fn.ret, CStruct) and not has_pointer_fields(fn.ret)):
                out.append((o, "ret", fn.ret))
                continue
            raise TranslationGap(f"observation ret of type {fn.ret} (pointers compare only within one run)")
        t = params.get(o)
        if t is None:
            raise TranslationGap(f"observation {o} is neither ret nor a parameter of {fn.name}")
        if isinstance(t, CPtr) and (isinstance(t.elem, CInt) or
                                    (isinstance(t.elem, CStruct) and not has_pointer_fields(t.elem))):
            out.append((o, "mem", t))
        elif isinstance(t, (CInt, CStruct)) and not has_pointer_fields(t):
            continue          # a value parameter: no memory behind it (nothing observable)
        else:
            raise TranslationGap(f"observation {o} of type {t}")
    return out


def _cells(t: CPtr):
    """[(suffix, CInt)] of one element: '' for integers, '.f.g' per leaf for structs."""
    if isinstance(t.elem, CInt):
        return [("", t.elem)]
    return [("".join("." + p for p in path), lt) for path, lt in leaf_paths(t.elem)]


def _elem_spelling(t: CPtr) -> str:
    s = c_spelling(t.elem)
    return s[len("const "):] if s.startswith("const ") else s


def _obs_eq_c(b: CDEBuilder, kinds, run1: dict, run2: dict, strict=None) -> str:
    """checks._obs_eq as a C expression. run_k: {'ret': expr, o: (block, length, pre copy, post)}:
    return values equal; per cell i < N of an observed block: changed ⇒ in1 ∧ in2 ∧ post1 = post2,
    changed = (in1 ∧ post1 ≠ pre1) ∨ (in2 ∧ post2 ≠ pre2) (default saved state) or in1 ∨ in2 (strict);
    in_k = i < n_k (the extent ValidRegion(o, n_k) in requires, strict mode) else i < |block_k|."""
    cs = []
    for o, kind, t in kinds:
        if kind == "ret":
            cs.append(b.ctx.eq(CVal(run1["ret"], c_shape_of_ctype(t)), CVal(run2["ret"], c_shape_of_ctype(t))))
            continue
        et = _elem_spelling(t)
        (n1, pre1, post1), (n2, pre2, post2) = run1[o], run2[o]
        for i in range(b.N):
            in1, in2 = f"((uint64_t){i} < (uint64_t)({n1}))", f"((uint64_t){i} < (uint64_t)({n2}))"
            for suf, _ in _cells(t):
                c = lambda base: f"(({et} *)({base}))[{i}]{suf}"
                if strict:
                    changed = f"({in1} || {in2})"
                else:
                    changed = f"(({in1} && {c(post1)} != {c(pre1)}) || ({in2} && {c(post2)} != {c(pre2)}))"
                cs.append(f"(!{changed} || ({in1} && {in2} && {c(post1)} == {c(post2)}))")
    return "(" + " && ".join(cs) + ")" if cs else "1"


def _block_len(expr: str, t: CPtr) -> str:
    return f"(({expr}) ? __CPROVER_OBJECT_SIZE({expr}) / sizeof({_elem_spelling(t)}) : 0)"


def _record_obs(b: CDEBuilder, kinds, run: dict, rid: str):
    for o, kind, t in kinds:
        if kind == "ret":
            b.record_c(f"{rid}.ret", run["ret"], t)
        elif b.mode == "cover":
            n, _, post = run[o]
            et = _elem_spelling(t)
            b.record(f"{rid}.{o}#len", f"(uint64_t)({n})", 64, False)
            for i in range(b.N):
                for suf, lt in _cells(t):
                    key = f"{rid}.{o}[{i}]" + suf
                    b.inputs[key] = (lt.bits, lt.signed)
                    b.emit(f"if ({i} < ({n})) __CPROVER_input(\"{key}\", ({int_ctype(64, lt.signed)})"
                           f"((({et} *)({post}))[{i}]{suf}));")


# ---------------------------------------------------------------- D-entry


def harness_d_entry(project, cx, ep: str, obs: list, m, saved, mode: str) -> Harness:
    """Two runs of the entry point: equal beta (and saved state) but different observations."""
    fn = cx.prog[ep]
    kinds = _obs_kinds(cx, fn, obs)
    strict = saved is not None
    b = CDEBuilder(project, cx.structs, mode)
    xs = [b.make_inputs(fn, p) for p in ("x1", "x2")]
    for x in xs:
        b.use(x)
        b.domain(m)
    if saved:
        vals = []
        for i, x in enumerate(xs):
            b.use(x)
            row = []
            for name, t in saved:
                v = b.value(t, "pre", "saved")
                b.side_assume()
                row.append(b.bind(v, f"saved{i + 1}_{name}"))
            vals.append(row)
        for (name, _), a1, a2 in zip(saved, *vals):
            b.assume(b.ctx.eq(a1, a2))
            b.record_value(a1, f"saved.{name}")
    runs = [{}, {}]
    for i, x in enumerate(xs):
        for o, kind, t in kinds:
            if kind != "mem":
                continue
            blk = x[o][0]
            n = b.fresh("n")
            b.emit(f"size_t {n} = {_block_len(blk, t)};")
            if strict:
                ext = _extent(b, m, x, o)
                if ext is not None:
                    n2 = b.fresh("ext")
                    b.emit(f"uint64_t {n2} = {ext};")
                    n = n2
            pre = b.fresh("pre")
            b.emit(f"void *{pre} = {blk} ? sa_rt_copy({blk}, __CPROVER_OBJECT_SIZE({blk})) : 0;")
            runs[i][o] = (n, pre, blk)
    b.body.append(("snapshot",))
    rets = [b.call(fn, x, f"r{i + 1}") for i, x in enumerate(xs)]
    for i, r in enumerate(rets):
        if r is not None:
            runs[i]["ret"] = r[0]
    betas = []
    for i, (x, r) in enumerate(zip(xs, rets)):
        b.use(x, r, pre_live=False)
        vals = [b.value(m.gamma_ret, None, "beta")] + [b.value(t, None, "beta") for t in m.gamma_post.values()]
        b.side_assume()
        vals = [b.bind(v, f"beta{i + 1}") for v in vals]
        betas.append(vals)
    b.goal("reach", "1", "requires admits two defined executions")
    for v1, v2 in zip(*betas):
        b.assume(b.ctx.eq(v1, v2))
    for j, v in enumerate(betas[0]):
        b.record_value(v, f"beta.{j}")
    for i in range(2):
        _record_obs(b, kinds, runs[i], f"obs{i + 1}")
    b.goal("D", f"!{_obs_eq_c(b, kinds, runs[0], runs[1], strict)}",
           "equal beta (and saved state) => equal observations")
    return _finish(b, project)


def _extent(b, m, x, o):
    """C expression of n for `ValidRegion(o, n)` in m's requires (pre-state), or None."""
    from ..checks import _conjuncts
    for d in _conjuncts(m.domain):
        if isinstance(d, dsl.ValidRegion) and d.p == dsl.Var(o):
            b.use(x)
            n = b.ctx.as_u64(b.ctx.tr(d.n, "pre"))
            b.ctx.side = []
            return n
    return None


# ---------------------------------------------------------------- D-cut


def _decls(project):
    d = project.__dict__.get("_cbmc_decls", False)
    if d is False:
        try:
            from .decls import extract
            d = extract(project.root)
        except Exception:     # noqa: BLE001 (declarations are only used for exact spellings)
            d = None
        project.__dict__["_cbmc_decls"] = d
    return d


def _spellings(project, fn):
    """(return spelling, [param spellings]) of C function fn, exact when decls.py found it."""
    d = _decls(project)
    fd = d.functions.get(fn.name) if d is not None else None
    sp = [c_spelling(t) for _, t in fn.params]
    rs = c_spelling(fn.ret)
    if fd is not None and len(fd.param_spellings) == len(fn.params):
        sp = [s if s and "[" not in s and "(" not in s else c for s, c in zip(fd.param_spellings, sp)]
        if fd.ret_spelling and "(" not in fd.ret_spelling and "[" not in fd.ret_spelling:
            rs = fd.ret_spelling
    return rs, sp


def _code_chars(text: str, i: int = 0):
    """(index, character) of the code characters from i on (comments, strings, characters skipped)."""
    n = len(text)
    while i < n:
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        c = text[i]
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            continue
        yield i, c
        i += 1


def _body_span(text: str, line: int):
    """(index of `{`, index of the matching `}`) of the function defined at `line`."""
    start = sum(len(l) + 1 for l in text.split("\n")[:line - 1])
    depth, o = 0, None
    for i, c in _code_chars(text, start):
        if c == "{":
            if o is None:
                o = i
            depth += 1
        elif c == "}" and o is not None:
            depth -= 1
            if depth == 0:
                return o, i
    raise TranslationGap("function body not found in the source")


def _nested_call(fn, callee) -> bool:
    class V(c_ast.NodeVisitor):
        found = False

        def visit_FuncCall(self, node):
            if isinstance(node.name, c_ast.ID) and node.name.name == callee:
                for a in (node.args.exprs if node.args else []):
                    for sub in _walk(a):
                        if isinstance(sub, c_ast.FuncCall) and isinstance(sub.name, c_ast.ID) and \
                                sub.name.name == callee:
                            self.found = True
            self.generic_visit(node)
    v = V()
    v.visit(fn.body)
    return v.found


def _walk(n):
    yield n
    for _, c in n.children():
        yield from _walk(c)


def cut_source(project, cx, ep: str, callee: str, ret_sp: str, param_sp: list):
    """(path, text) of the source file defining `ep`, with every direct call of `callee` inside
    ep's body routed through `callee__sa_cut(site, ...)`; `site` is the call's index in source order
    (__COUNTER__ at macro expansion), checked against the call sites the front end found."""
    fn = cx.prog[ep]
    if not fn.line:
        raise TranslationGap(f"no source line for {ep}")
    if _nested_call(fn, callee):
        raise TranslationGap(f"a call of {callee} inside the arguments of another: sites are ambiguous")
    srcs = _sources(project)
    start = 1
    for p in srcs:
        text = Path(p).read_text()
        n = text.count("\n") + 1
        if start <= fn.line < start + n:
            local = fn.line - start + 1
            break
        start += n
    else:
        raise TranslationGap(f"source file of {ep} not found")
    path = str(Path(p).resolve())
    o, c = _body_span(text, local)
    lo, lc = text.count("\n", 0, o) + 1, text.count("\n", 0, c) + 1
    nsites = sum(1 for x in cx.project.calls.get(ep, []) if x == callee)
    ps = ", ".join(["int"] + param_sp)
    ins = ["enum { sa_cut_base_ = __COUNTER__ };",
           f"{ret_sp} {callee}__sa_cut({ps});",
           f"#define {callee}(...) {callee}__sa_cut(__COUNTER__ - sa_cut_base_ - 1, ##__VA_ARGS__)",
           f'#line {lo} "{path}"']
    tail = [f'_Static_assert(__COUNTER__ - sa_cut_base_ - 1 == {nsites}, "call sites of {callee} in {ep}");',
            f'#line {lc} "{path}"']
    out = (text[:o + 1] + "\n" + "\n".join(ins) + "\n" + text[o + 1:c] + "\n" + "\n".join(tail) + "\n" + "}" +
           f"\n#undef {callee}\n#line {lc} \"{path}\"\n" + text[c + 1:])
    return path, out


def _slots(name_expr: dict, fc):
    """Pointer slots of the callee's arguments: [(lvalue, CPtr)] — pointer parameters and pointer
    fields of struct parameters (pointees with pointer fields of their own: a gap)."""
    out = []
    for n, t in fc.params:
        e = name_expr[n]
        if isinstance(t, CPtr):
            out.append((e, t))
        elif isinstance(t, CStruct):
            for path, lt in leaf_paths(t):
                if isinstance(lt, (CPtr, CFunPtr)):
                    out.append((e + "".join("." + p for p in path), lt))
        elif not isinstance(t, CInt):
            raise TranslationGap(f"parameter {n} of {fc.name} of type {t}")
    for e, t in out:
        if not isinstance(t, CPtr) or not isinstance(t.elem, (CInt, CStruct)) or has_pointer_fields(t.elem):
            raise TranslationGap(f"D-cut of {fc.name}: argument memory of type {t} (pointers inside the "
                                 "pointee are not havocked yet)")
    return out


def harness_cut(project, cx, ep: str, obs: list, callee: str, k: int, mf, m_ep, effects: bool,
                mode: str) -> Harness:
    fep, fc = cx.prog[ep], cx.prog[callee]
    kinds = _obs_kinds(cx, fep, obs)
    ret_sp, param_sp = _spellings(project, fc)
    b = CDEBuilder(project, cx.structs, mode)
    path, text = cut_source(project, cx, ep, callee, ret_sp, param_sp)
    b.replace[path] = text
    b.include_dirs.append(os.path.dirname(path))
    b.globals.append("static int sa_cut_mode; static size_t sa_cut_seen, sa_cut_j; static _Bool sa_cut_hit;")
    void = isinstance(fc.ret, CVoid)
    if isinstance(fc.ret, CFunPtr) or (not void and not isinstance(fc.ret, (CInt, CStruct, CPtr))):
        raise TranslationGap(f"{callee} returns {fc.ret}")
    pnames = {n: f"sa_a_{n}" for n, _ in fc.params}
    if not effects:
        for n, t in fc.params:
            if not isinstance(t, (CInt, CStruct)) or has_pointer_fields(t):
                raise TranslationGap(f"parameter {n} of {callee} of type {t}")
    slots = _slots(pnames, fc) if effects else []
    j0 = b.nslots
    b.nslots += len(slots)

    # ---- main: inputs of the entry point, two runs
    x = b.make_inputs(fep, "x")
    b.use(x)
    b.domain(m_ep)
    nd = b.fresh("j")
    b.emit(f"size_t {nd}; sa_cut_j = {nd};")
    # the second run gets fresh copies of the input blocks (restoring the first run's blocks in
    # place with __CPROVER_array_copy makes CBMC's formula explode: measured > 60 s vs 1 s)
    x2 = dict(x)
    for n_, t in fep.params:
        e_ = x[n_][0]
        if isinstance(t, CPtr):
            if has_pointer_fields(t.elem):
                raise TranslationGap(f"{ep}.{n_}: input blocks with pointers inside are not re-run yet")
            v2 = b.fresh("x2")
            b.emit(f"{c_spelling(t)} {v2} = {e_} ? ({c_spelling(t)})sa_rt_copy({e_}, "
                   f"__CPROVER_OBJECT_SIZE({e_})) : 0;")
            x2[n_] = (v2, t)
        elif isinstance(t, CStruct) and has_pointer_fields(t):
            v2 = b.fresh("x2")
            b.emit(f"{c_spelling(t)} {v2} = {e_};")
            for path, lt in leaf_paths(t):
                if not isinstance(lt, CPtr):
                    continue
                if has_pointer_fields(lt.elem):
                    raise TranslationGap(f"{ep}.{n_}: input blocks with pointers inside are not re-run yet")
                fl = v2 + "".join("." + q for q in path)
                b.emit(f"if (__builtin_types_compatible_p(__typeof__({fl}), __typeof__(&({fl})[0])) && "
                       f"(void *)(({fl})) != 0) *(__typeof__(&({fl})[0]) *)&({fl}) = "
                       f"(__typeof__(&({fl})[0]))sa_rt_copy((void *)({fl}), __CPROVER_OBJECT_SIZE({fl}));")
            x2[n_] = (v2, t)
    runs = [{}, {}]
    for o, kind, t in kinds:
        if kind == "mem":
            blk = x[o][0]
            n = b.fresh("n")
            b.emit(f"size_t {n} = {_block_len(blk, t)};")
            pre = b.fresh("pre")
            b.emit(f"void *{pre} = {blk} ? sa_rt_copy({blk}, __CPROVER_OBJECT_SIZE({blk})) : 0;")
            runs[0][o] = (n, pre, blk)
            runs[1][o] = (n, pre, x2[o][0])
    hits = []
    rets = []
    for i, xi in enumerate((x, x2)):
        b.emit(f"sa_cut_mode = {i}; sa_cut_seen = 0; sa_cut_hit = 0;")
        r = b.call(fep, xi, f"r{i + 1}")
        rets.append(r)
        h = b.fresh("hit")
        b.emit(f"_Bool {h} = sa_cut_hit;")
        hits.append(h)
        if r is not None:
            runs[i]["ret"] = r[0]
    b.goal("reach", f"{hits[0]} && {hits[1]}", f"some execution of {ep} reaches the cut call of {callee}")
    b.assume(f"{hits[0]} && {hits[1]}")

    # ---- the wrapper
    betas = [None, None]

    def beta_of(vars_, ret, tag):
        b.use(vars_, ret, pre_live=False)
        vals = [b.value(mf.gamma_ret, None, "beta")] + [b.value(t, None, "beta") for t in mf.gamma_post.values()]
        b.side_assume()
        out = [b.global_value(v, f"{tag}_{i}") for i, v in enumerate(vals)]
        return out

    def register_actual():
        for jj, (e, t) in enumerate(slots):
            j = j0 + jj
            b.emit(f"if ({e} != 0 && __CPROVER_r_ok({e}, 1)) {{ char *sa_b = (char *){e} - "
                   f"__CPROVER_POINTER_OFFSET({e}); sa_dobj_{j} = sa_b; "
                   f"sa_dsh_{j} = sa_rt_copy(sa_b, __CPROVER_OBJECT_SIZE({e})); }}")

    def clear():
        for jj in range(len(slots)):
            b.emit(f"sa_dobj_{j0 + jj} = 0; sa_dsh_{j0 + jj} = 0;")

    def call_line(args: dict, var: str):
        al = ", ".join(args[n][0] for n, _ in fc.params)
        if void:
            b.emit(f"{callee}({al});")
            return None
        b.emit(f"{ret_sp} {var} = {callee}({al});")
        return (var, fc.ret)

    def actual():
        vars_ = {n: (pnames[n], t) for n, t in fc.params}
        if effects:
            register_actual()
            b.use(vars_)
            b.domain(mf)
        r = call_line(vars_, "sa_v")
        betas[0] = beta_of(vars_, r, "b1")
        clear()
        b.emit("return;" if void else "return sa_v;")

    def alternative():
        if not effects:
            y = b.make_inputs(fc, "y")
            b.use(y)
            b.domain(mf)
            r = call_line(y, "sa_v")
            betas[1] = beta_of(y, r, "b2")
            b.emit("return;" if void else "return sa_v;")
            return
        alt = {}
        for n, t in fc.params:
            v = f"sa_alt_{n}"
            sp = param_sp[[p for p, _ in fc.params].index(n)]
            if isinstance(t, CInt):
                b.emit(f"{sp} {v};")
                b.record(f"y.{n}", v, t.bits, t.signed)
            else:
                b.emit(f"{sp} {v} = {pnames[n]};")
                if isinstance(t, CStruct):
                    for p_, lt in leaf_paths(t):
                        if isinstance(lt, CInt):
                            nv = b.fresh("nd")
                            acc = v + "".join("." + q for q in p_)
                            b.emit(f"{c_spelling(lt)} {nv}; {acc} = {nv};")
                            b.record(f"y.{n}." + ".".join(p_), acc, lt.bits, lt.signed)
            alt[n] = (v, t)
        aslots = _slots({n: v for n, (v, _) in alt.items()}, fc)
        fresh_objs = []
        for jj, (e, t) in enumerate(aslots):
            j = j0 + jj
            et = _elem_spelling(t)
            b.emit(f"char *sa_sb_{jj} = 0, *sa_sA_{jj} = 0, *sa_sP_{jj} = 0; size_t sa_ssz_{jj} = 0;")
            b.emit(f"if ({e} != 0 && __CPROVER_r_ok({e}, 1)) {{")
            b.emit(f"  size_t sa_off = __CPROVER_POINTER_OFFSET({e}); sa_ssz_{jj} = __CPROVER_OBJECT_SIZE({e});")
            b.emit(f"  sa_sb_{jj} = (char *){e} - sa_off;")
            b.emit(f"  __CPROVER_assume(sa_ssz_{jj} % sizeof({et}) == 0);")
            if t.const:
                b.emit(f"  sa_sP_{jj} = (char *)malloc(sa_ssz_{jj}); __CPROVER_assume(sa_sP_{jj} != 0);")
                b.emit(f"  {e} = ({c_spelling(t)})(sa_sP_{jj} + sa_off);")
                b.emit(f"  sa_dobj_{j} = sa_sP_{jj}; sa_dsh_{j} = sa_rt_copy(sa_sP_{jj}, sa_ssz_{jj});")
                fresh_objs.append(f"sa_sP_{jj}")
            else:
                b.emit(f"  sa_sA_{jj} = (char *)sa_rt_copy(sa_sb_{jj}, sa_ssz_{jj});")
                b.emit(f"  __CPROVER_havoc_object(sa_sb_{jj});")
                b.emit(f"  sa_sP_{jj} = (char *)sa_rt_copy(sa_sb_{jj}, sa_ssz_{jj});")
                b.emit(f"  sa_dobj_{j} = sa_sb_{jj}; sa_dsh_{j} = sa_sP_{jj};")
            b.emit("}")
        b.use(alt)
        b.domain(mf)
        r = call_line(alt, "sa_v")
        for jj, (e, t) in enumerate(aslots):
            if t.const:
                continue
            et = _elem_spelling(t)
            conds = []
            for suf, _ in _cells(t):
                cur, P, A = (f"(({et} *)sa_sb_{jj})[sa_i]{suf}", f"(({et} *)sa_sP_{jj})[sa_i]{suf}",
                             f"(({et} *)sa_sA_{jj})[sa_i]{suf}")
                conds.append(f"({cur} != {P} || {P} == {A})")
            b.emit(f"if (sa_sb_{jj}) for (size_t sa_i = 0; sa_i < sa_ssz_{jj} / sizeof({et}); sa_i++) "
                   f"__CPROVER_assume({' && '.join(conds)});")
        if r is not None and fresh_objs:
            rptrs = [r[0]] if isinstance(fc.ret, CPtr) else \
                [r[0] + "".join("." + p for p in path) for path, lt in leaf_paths(fc.ret)
                 if isinstance(lt, CPtr)] if isinstance(fc.ret, CStruct) else []
            for rp in rptrs:
                for fo in fresh_objs:
                    b.emit(f"__CPROVER_assume(!__CPROVER_same_object({rp}, {fo}));")
        betas[1] = beta_of(alt, r, "b2")
        clear()
        b.emit("return;" if void else "return sa_v;")

    head = [f"{ret_sp} {callee}__sa_cut(int sa_site" + "".join(f", {sp} {pnames[n]}" for (n, _), sp in
                                                               zip(fc.params, param_sp)) + ") {"]
    al = ", ".join(pnames[n] for n, _ in fc.params)
    passthru = f"{callee}({al}); return;" if void else f"return {callee}({al});"
    head.append(f"    if (sa_site != {k} || sa_cut_seen++ != sa_cut_j) {{ {passthru} }}")
    head.append("    sa_cut_hit = 1;")
    body_a = b.in_function(actual)
    body_b = b.in_function(alternative)
    wrapper = head + ["    if (sa_cut_mode == 0) {"] + ["        " + l for l in body_a] + ["    }"] + \
        ["    " + l for l in body_b] + ["}"]
    b.wrappers.append("\n".join(wrapper))
    b.copies["y"] = (callee, list(fc.params))
    # ---- the goal
    beq = " && ".join(b.ctx.eq(v1, v2) for v1, v2 in zip(*betas)) or "1"
    for i in range(2):
        for jj, v in enumerate(betas[i]):
            b.record_value(v, f"beta{i + 1}.{jj}")
        _record_obs(b, kinds, runs[i], f"obs{i + 1}")
    b.goal("D", f"({beq}) && !{_obs_eq_c(b, kinds, runs[0], runs[1])}",
           f"equal beta_{callee} at the cut => equal observations of {ep}")
    return _finish(b, project)

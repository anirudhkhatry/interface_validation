"""DSL terms and predicates -> C expressions over harness values (docs/cbmc_backend_plan.md).

The translation mirrors `semantics.TermEval` term by term; every construct it cannot render
raises `TranslationGap`, which the checks report as inconclusive (never as a refutation).

Value shapes (static: each term has one, computed with its C expression):

    ('lit',)                    an untyped integer literal (LitV): takes its partner's type
    ('int', bits, signed)       C integer of the term's width (int8_t ... int64_t, __int128 for Sum)
    ('bool',)                   a predicate's value (_Bool)
    ('ptr', CPtr)               a C pointer
    ('cstruct', CStruct)        a C struct value
    ('seq', bits, signed, kind) `struct seq_T { const T *p; size_t len; }`; kind 'seq' (Slice, VecView,
                                ...), 'mset' (Sorted(s): equal iff permutations) or 'set' (Set(s))
    ('opt', inner | None)       `struct { _Bool some; T val; }` (None: the payload type is unknown)
    ('res', ok | None, err | None)  `struct { _Bool ok; T okv; E errv; }`
    ('tup', (shapes...))        generated struct `f0, f1, ...`
    ('rstruct', Name)           generated `struct rs_Name` (fields from the declared Rust struct)
    ('unit',), ('range',)
    ('ext', ctype)              a W1-dsl extension scalar (float, char, enum), compared with ==

Memory reads: `state` is 'pre' or 'post'. Post reads current memory. Pre reads current memory while
the harness is still before the call (`pre_live`), and afterwards the snapshot through
`sa_pre(p)` (the shadow copy of p's object, taken just before the call). Every read records a
validity side condition (guard, condition, message), as `TermEval._require` does, with the guards of
the enclosing If / OptionIf / ResultIf / Implies; the harness turns them into checks or assumptions.

Extension hook (W1-dsl): `translate_ext(term, ctx)` / `ctype_ext(ty, ctx)` from
semadapt/cbmc/translate_ext.py, when present, are called first (see `Ctx.c`).

Integer arithmetic wraps at the term's width (bit-vector semantics), so it is computed in the
unsigned type of that width: the harness never has undefined behaviour of its own.
"""
from __future__ import annotations

import importlib.util

from .. import dsl
from ..types import (CFunPtr, CInt, CPtr, CStruct, CVoid, RBool, RInt, ROption, RRange, RRef, RResult, RSet,
                     RSlice, RStruct, RTuple, RUnit, RVec, TAny, Type)


class TranslationGap(Exception):
    """A term (or C type) the CBMC harness cannot render: the obligation is inconclusive."""


class CVal:
    """A translated term: C expression text and its shape (`lit` keeps the literal's value)."""
    __slots__ = ("expr", "shape", "lit")

    def __init__(self, expr: str, shape: tuple, lit: int | None = None):
        self.expr, self.shape, self.lit = expr, shape, lit

    def __repr__(self):
        return f"CVal({self.expr!r}, {self.shape})"


LIT = ("lit",)
BOOL = ("bool",)
UNIT = ("unit",)
RANGE = ("range",)


def int_shape(bits, signed):
    return ("int", bits, bool(signed))


def tag(bits, signed) -> str:
    """Element-type tag of the spec helpers: u8, i8, ..., i64."""
    if bits not in (8, 16, 32, 64):
        raise TranslationGap(f"no sequence helpers for {bits}-bit elements")
    return f"{'i' if signed else 'u'}{bits}"


def int_ctype(bits, signed) -> str:
    if bits == 128:
        return "__int128" if signed else "unsigned __int128"
    if bits not in (8, 16, 32, 64):
        raise TranslationGap(f"no C integer type of {bits} bits")
    return f"{'' if signed else 'u'}int{bits}_t"


def c_spelling(t: Type) -> str:
    """C spelling of a C type (cfront types), for harness declarations."""
    if isinstance(t, CInt):
        if t.boolean:
            return "_Bool"
        if t.bits == 8 and t.signed:
            return "char"
        return int_ctype(t.bits, t.signed)
    if isinstance(t, CVoid):
        return "void"
    if isinstance(t, CStruct):
        return t.typedef or f"struct {t.name}"
    if isinstance(t, CPtr):
        return f"{'const ' if t.const else ''}{c_spelling(t.elem)} *"
    raise TranslationGap(f"C type {t} has no harness spelling")


def c_lit(value: int, bits: int, signed: bool) -> str:
    """A C constant of the given type with the value taken modulo 2^bits (as z3's BitVecVal)."""
    u = value % (1 << bits)
    if bits == 128:
        hi, lo = u >> 64, u & ((1 << 64) - 1)
        return f"(({int_ctype(128, signed)})(((unsigned __int128){hi}ULL << 64) | {lo}ULL))"
    return f"(({int_ctype(bits, signed)}){u}ULL)"


def c_shape_of_ctype(t: Type) -> tuple:
    if isinstance(t, CInt):
        return int_shape(t.bits, t.signed)
    if isinstance(t, CPtr):
        return ("ptr", t)
    if isinstance(t, CStruct):
        return ("cstruct", t)
    raise TranslationGap(f"C value of type {t}")


class Ctx:
    """Translation context for one harness: generated types / equality functions, the C variables
    standing for the parameters of each copy, the return value, and side conditions."""

    def __init__(self, structs: dict):
        self._state = None                     # memory state of the term being translated (ctx.c)
        self.structs = structs                 # Rust struct name -> RStruct
        self.types: dict = {}                  # C type name -> definition (in dependency order)
        self.funcs: dict = {}                  # helper name -> definition
        self.vars: dict = {}                   # C parameter name -> (C expression, C type)
        self.ret: tuple | None = None          # (C expression, C type) of Return
        self.pre_live = True                   # pre-state reads go to current memory (before the call)
        self.side: list = []                   # [(guard C expr, condition C expr, message)]
        self.guards: list = []
        self.uses_pre = False                  # a pre-state read after the call (needs the snapshot)

    # ------------------------------------------------------------ the W1-dsl hook's interface
    # translate_ext(term, ctx) is called FIRST for every term and predicate (None: the core handles
    # it); it uses ctx.c(t) -> C expression of a subterm, ctx.ctype(ty) -> C type, ctx.type_of(t)
    # -> DSL type, ctx.require(cond, msg) -> a side condition (with the current guards).
    def c(self, t, state="__current__") -> str:
        return self.tr(t, self._state if state == "__current__" else state).expr

    def cval(self, t, state=None) -> CVal:
        return self.tr(t, state)

    def ctype(self, t) -> str:
        """C type name for a DSL/Rust/C type or a shape."""
        if isinstance(t, tuple):
            return self.cname(t)
        ext = _ext_ctype(t, self)
        if ext is not None:
            return ext
        if isinstance(t, (CInt, CPtr, CStruct, CVoid)):
            return c_spelling(t)
        return self.cname(self.rust_shape(t))

    def type_of(self, t):
        """DSL type of a term in this harness (dsl.TypeChecker over the C variables and Return)."""
        csig = dsl.CSig("harness", [(n, ct) for n, (_, ct) in self.vars.items()],
                        self.ret[1] if self.ret is not None else CVoid())
        tc = dsl.TypeChecker(csig, self.structs)
        for mode in ("state", "gamma", "alpha"):
            try:
                return tc.check(t, mode)
            except dsl.AdapterTypeError:
                continue
        return TAny()

    # ------------------------------------------------------------ shapes and C types
    def rust_shape(self, t: Type):
        while isinstance(t, RRef):
            t = t.inner
        if isinstance(t, RInt):
            return int_shape(t.bits, t.signed)
        if isinstance(t, CInt):
            return int_shape(t.bits, t.signed)
        if isinstance(t, RBool):
            return BOOL
        if isinstance(t, (RSlice, RVec)) and isinstance(t.elem, (RInt, CInt)):
            return ("seq", t.elem.bits, t.elem.signed, "seq")
        if isinstance(t, RSet) and isinstance(t.elem, (RInt, CInt)):
            return ("seq", t.elem.bits, t.elem.signed, "set")
        if isinstance(t, ROption):
            return ("opt", None if isinstance(t.inner, TAny) else self.rust_shape(t.inner))
        if isinstance(t, RResult):
            return ("res", None if isinstance(t.ok, TAny) else self.rust_shape(t.ok),
                    None if isinstance(t.err, TAny) else self.rust_shape(t.err))
        if isinstance(t, RTuple):
            return ("tup", tuple(self.rust_shape(i) for i in t.items))
        if isinstance(t, RStruct):
            return ("rstruct", t.name)
        if isinstance(t, RUnit):
            return UNIT
        if isinstance(t, RRange):
            return RANGE
        if isinstance(t, (CPtr, CStruct)):
            return c_shape_of_ctype(t)
        if type(t).__name__ == "RBox":                       # W1-dsl: Option<Box<T>> payloads
            return self.rust_shape(t.inner)
        ext = _ext_ctype(t, self)                            # W1-dsl: float, char, str, enum
        if ext == "struct seq_u8":
            return ("seq", 8, False, "seq")
        if ext is not None:
            return ("ext", ext)
        raise TranslationGap(f"no C representation for the Rust type {t}")

    def shape_of_type(self, t, pred=False):
        if pred or isinstance(t, RBool):
            return BOOL
        if isinstance(t, TAny):
            return int_shape(64, True)
        if isinstance(t, (CInt, CPtr, CStruct)):
            return c_shape_of_ctype(t)
        return self.rust_shape(t)

    def mangle(self, s) -> str:
        if s is None:
            return "none"
        k = s[0]
        if k == "int":
            return f"{'i' if s[2] else 'u'}{s[1]}"
        if k == "lit":
            return "i32"
        if k == "bool":
            return "b"
        if k == "seq":
            return f"seq_{tag(s[1], s[2])}"
        if k == "opt":
            return f"opt_{'none' if s[1] is None else self.mangle(s[1])}"
        if k == "res":
            return "res_" + "_".join("none" if x is None else self.mangle(x) for x in s[1:])
        if k == "tup":
            return f"tup{len(s[1])}_" + "_".join(self.mangle(x) for x in s[1]) + "_end"
        if k == "rstruct":
            return f"rs_{s[1]}"
        if k == "unit":
            return "unit"
        if k == "range":
            return "range"
        if k == "cstruct":
            return "c_" + (s[1].typedef or s[1].name)
        if k == "ext":
            return "x_" + "".join(ch if ch.isalnum() else "_" for ch in s[1])
        if k == "ptr":
            raise TranslationGap("pointer-valued components of target values")
        raise TranslationGap(f"shape {s}")

    def cname(self, s) -> str:
        """C type of a shape (generated struct types are registered in `types`)."""
        k = s[0]
        if k == "lit":
            return "int32_t"
        if k == "int":
            return int_ctype(s[1], s[2])
        if k == "bool":
            return "_Bool"
        if k == "seq":
            return f"struct seq_{tag(s[1], s[2])}"
        if k == "unit":
            return "sa_unit"
        if k == "range":
            return "sa_range"
        if k == "ptr":
            return c_spelling(s[1])
        if k == "ext":
            return s[1]
        if k == "cstruct":
            return c_spelling(s[1])
        name = self.mangle(s)
        if name in self.types:
            return f"struct {name}"
        if k == "opt":
            body = "_Bool some;" + ("" if s[1] is None else f" {self.cname(s[1])} val;")
        elif k == "res":
            body = "_Bool ok;" + ("" if s[1] is None else f" {self.cname(s[1])} okv;") + \
                   ("" if s[2] is None else f" {self.cname(s[2])} errv;")
        elif k == "tup":
            body = " ".join(f"{self.cname(x)} f{i};" for i, x in enumerate(s[1]))
        elif k == "rstruct":
            st = self.structs.get(s[1])
            if st is None:
                raise TranslationGap(f"unknown Rust struct {s[1]}")
            self.types[name] = None     # reserve (recursive structs are a gap below)
            body = " ".join(f"{self.cname(self.field_shape(st, f))} {f};" for f, _ in st.fields) or "char _;"
        else:
            raise TranslationGap(f"shape {s}")
        self.types[name] = f"struct {name} {{ {body} }};"
        return f"struct {name}"

    def field_shape(self, st: RStruct, f: str):
        return self.rust_shape(st.field(f))

    # ------------------------------------------------------------ side conditions
    def require(self, cond: str, msg: str):
        g = " && ".join(f"({x})" for x in self.guards) if self.guards else "1"
        self.side.append((g, cond, msg))

    def guarded(self, cond: str, fn):
        self.guards.append(cond)
        try:
            return fn()
        finally:
            self.guards.pop()

    def mem(self, p: str, state, elem_c: str) -> str:
        """Pointer through which `state` memory at `p` is read."""
        if state is None:
            raise TranslationGap("memory read outside Pre/Post")
        if state == "pre" and not self.pre_live:
            self.uses_pre = True
            return f"(({elem_c} *)sa_pre({p}))"
        return f"({p})"

    def valid(self, p: CVal, n: str, state) -> str:
        t = p.shape[1]
        if isinstance(t.elem, CVoid):
            raise TranslationGap("validity of a void pointer region")
        q = self.mem(p.expr, state, _const(t.elem))
        return f"sa_rt_valid({q}, {n}, sizeof({c_spelling(t.elem)}))"

    # ------------------------------------------------------------ helpers
    def as_u64(self, v: CVal) -> str:
        if v.shape == LIT:
            return c_lit(v.lit, 64, False)
        if v.shape[0] != "int":
            raise TranslationGap(f"expected an integer, got {v.shape[0]}")
        return f"((uint64_t)({v.expr}))"

    def pair(self, a: CVal, b: CVal):
        """semantics._pair: literals take the other operand's type; two literals are i64."""
        if a.shape == LIT and b.shape == LIT:
            a = CVal(c_lit(a.lit, 64, True), int_shape(64, True))
        if a.shape == LIT:
            if b.shape[0] != "int":
                raise TranslationGap("literal against a non-integer")
            a = CVal(c_lit(a.lit, b.shape[1], b.shape[2]), b.shape)
        if b.shape == LIT:
            if a.shape[0] != "int":
                raise TranslationGap("literal against a non-integer")
            b = CVal(c_lit(b.lit, a.shape[1], a.shape[2]), a.shape)
        return a, b

    def concrete(self, v: CVal) -> CVal:
        """semantics._concrete_int: a bare literal becomes an i32."""
        if v.shape == LIT:
            return CVal(c_lit(v.lit, 32, True), int_shape(32, True))
        return v

    def convert(self, v: CVal, bits, signed) -> CVal:
        if v.shape == LIT:
            return CVal(c_lit(v.lit, bits, signed), int_shape(bits, signed))
        if v.shape[0] != "int":
            raise TranslationGap(f"integer conversion of a {v.shape[0]}")
        return CVal(f"(({int_ctype(bits, signed)})({v.expr}))", int_shape(bits, signed))

    def coerce(self, v: CVal, want) -> CVal:
        """Make `v` a value of shape `want` (literal typing, None payloads), else a gap."""
        if want is None or v.shape == want:
            return v
        if want[0] == "int" and (v.shape == LIT or v.shape[0] == "int"):
            if v.shape == LIT or v.shape[1:] == want[1:]:
                return self.convert(v, want[1], want[2])
            raise TranslationGap(f"integer widths differ: {v.shape} / {want}")
        if want == BOOL and v.shape == BOOL:
            return v
        if want[0] == "seq" and v.shape[0] == "seq" and v.shape[1:3] == want[1:3]:
            if v.shape[3] != want[3]:
                raise TranslationGap(f"a {v.shape[3]} value where a {want[3]} is expected")
            return v
        if want[0] == "opt" and v.shape[0] == "opt":
            if v.shape[1] is None:
                return CVal(f"(({self.cname(want)}){{ .some = ({v.expr}).some }})", want)
            if want[1] is not None and v.shape[1][0] in ("int", "lit") and want[1][0] == "int":
                return self.call_fn(f"coerce_{self.mangle(v.shape)}_to_{self.mangle(want)}", want, [v],
                                    lambda: f"{self.cname(want)} r = {{ .some = a0.some }}; "
                                            f"if (a0.some) r.val = ({self.cname(want[1])})a0.val; return r;")
        if want[0] == "res" and v.shape[0] == "res":
            parts = ["r.ok = a0.ok;"]
            for i, f in ((1, "okv"), (2, "errv")):
                if v.shape[i] is None or want[i] is None:
                    continue
                if v.shape[i] != want[i]:
                    if v.shape[i][0] == "int" and want[i][0] == "int":
                        parts.append(f"r.{f} = ({self.cname(want[i])})a0.{f};")
                        continue
                    raise TranslationGap(f"Result payloads differ: {v.shape} / {want}")
                parts.append(f"r.{f} = a0.{f};")
            return self.call_fn(f"coerce_{self.mangle(v.shape)}_to_{self.mangle(want)}", want, [v],
                                lambda: f"{self.cname(want)} r = {{0}}; " + " ".join(parts) + " return r;")
        if want[0] == "tup" and v.shape[0] == "tup" and len(want[1]) == len(v.shape[1]):
            items = [self.coerce(CVal(f"({v.expr}).f{i}", s), w) for i, (s, w) in enumerate(zip(v.shape[1], want[1]))]
            return CVal(f"(({self.cname(want)}){{ {', '.join(i.expr for i in items)} }})", want)
        raise TranslationGap(f"cannot use a {v.shape[0]} value as {want[0]}")

    def call_fn(self, name, ret_shape, args: list, body):
        """Call a generated helper `name(a0, a1, ...)` (defined once from `body()`)."""
        if name not in self.funcs:
            self.funcs[name] = None
            ps = ", ".join(f"{self.cname(a.shape)} a{i}" for i, a in enumerate(args))
            self.funcs[name] = f"static {self.cname(ret_shape)} {name}({ps}) {{ {body()} }}"
        return CVal(f"{name}({', '.join(a.expr for a in args)})", ret_shape)

    def unify(self, a: CVal, b: CVal):
        """Branches of an If: a common shape (literal typing, None payloads)."""
        if a.shape == LIT or b.shape == LIT:      # semantics: If(p, x, 0) types the literal (two: i64)
            return self.pair(a, b)
        if a.shape == b.shape:
            return a, b
        try:
            if _more_specific(a.shape, b.shape):
                return a, self.coerce(b, a.shape)
            return self.coerce(a, b.shape), b
        except TranslationGap:
            raise TranslationGap(f"If branches of different shapes {a.shape} / {b.shape}")

    # ------------------------------------------------------------ equality
    def eq(self, a: CVal, b: CVal, same_run=False) -> str:
        """values.val_eq as a C boolean expression."""
        sa, sb = a.shape, b.shape
        if sa == UNIT and sb == UNIT:
            return "1"
        if sa == LIT or sb == LIT:
            if sa == LIT and sb == LIT:
                return "1" if a.lit == b.lit else "0"
            lit, other = (a, b) if sa == LIT else (b, a)
            if other.shape[0] == "int":
                return f"(({other.expr}) == {c_lit(lit.lit, other.shape[1], other.shape[2])})"
            if other.shape == BOOL:
                return f"(({other.expr}) == {1 if lit.lit else 0})" if lit.lit in (0, 1) else "0"
            raise TranslationGap(f"literal compared with a {other.shape[0]}")
        if sa[0] == "int" and sb[0] == "int":
            if sa[1:] != sb[1:]:
                b = self.convert(b, sa[1], sa[2])
            return f"(({a.expr}) == ({b.expr}))"
        if sa == BOOL or sb == BOOL:
            for v in (a, b):
                if v.shape != BOOL and v.shape[0] != "int":
                    raise TranslationGap(f"bool compared with a {v.shape[0]}")
            return f"((!!({a.expr})) == (!!({b.expr})))"
        if same_run and sa[0] == "ptr" and sb[0] == "ptr":
            return f"((const void *)({a.expr}) == (const void *)({b.expr}))"
        if sa[0] == "seq" and sb[0] == "seq":
            if sa[1:3] != sb[1:3]:
                raise TranslationGap(f"sequences of different element types {sa} / {sb}")
            t = tag(sa[1], sa[2])
            ka, kb = sa[3], sb[3]
            if ka == "mset" and kb == "seq":
                a, b, ka, kb = b, a, kb, ka
            fn = f"sa_eq_{ka}_{kb}_{t}"
            if ka == kb == "seq":
                body = f"return sa_seq_eq_{t}(a0.p, a0.len, a1.p, a1.len);"
            elif ka == kb == "set":
                body = f"return sa_set_eq_{t}(a0.p, a0.len, a1.p, a1.len);"
            elif ka == kb == "mset":
                body = f"return sa_mset_eq_{t}(a0.p, a0.len, a1.p, a1.len);"
            elif ka == "seq" and kb == "mset":      # a plain Vec equals Sorted(s): same multiset, ascending
                body = f"return sa_mset_eq_{t}(a1.p, a1.len, a0.p, a0.len) && sa_sorted_{t}(a0.p, a0.len);"
            else:
                raise TranslationGap(f"cannot compare a {ka} with a {kb}")
            return self.call_fn(fn, BOOL, [a, b], lambda: body).expr
        if sa[0] == "opt" and sb[0] == "opt":
            if sa[1] is None or sb[1] is None:
                return f"(({a.expr}).some == ({b.expr}).some && !(({a.expr}).some && ({b.expr}).some))"
            return self.call_fn(f"sa_eq_{self.mangle(sa)}__{self.mangle(sb)}", BOOL, [a, b], lambda: (
                f"return a0.some == a1.some && (!(a0.some && a1.some) || "
                f"{self.eq(CVal('a0.val', sa[1]), CVal('a1.val', sb[1]))});")).expr
        if sa[0] == "res" and sb[0] == "res":
            def body():
                cs = ["a0.ok == a1.ok"]
                if sa[1] is not None and sb[1] is not None:
                    cs.append(f"(!(a0.ok && a1.ok) || {self.eq(CVal('a0.okv', sa[1]), CVal('a1.okv', sb[1]))})")
                elif sa[1] is not None or sb[1] is not None:
                    cs.append("!(a0.ok && a1.ok)")
                if sa[2] is not None and sb[2] is not None:
                    cs.append(f"((a0.ok || a1.ok) || {self.eq(CVal('a0.errv', sa[2]), CVal('a1.errv', sb[2]))})")
                elif sa[2] is not None or sb[2] is not None:
                    cs.append("(a0.ok || a1.ok)")
                return f"return {' && '.join(cs)};"
            return self.call_fn(f"sa_eq_{self.mangle(sa)}__{self.mangle(sb)}", BOOL, [a, b], body).expr
        if sa[0] == "tup" and sb[0] == "tup":
            if len(sa[1]) != len(sb[1]):
                return "0"
            return self.call_fn(f"sa_eq_{self.mangle(sa)}__{self.mangle(sb)}", BOOL, [a, b], lambda: "return " + (
                " && ".join(self.eq(CVal(f"a0.f{i}", x), CVal(f"a1.f{i}", y))
                            for i, (x, y) in enumerate(zip(sa[1], sb[1]))) or "1") + ";").expr
        if sa[0] == "ext" and sb[0] == "ext" and sa == sb:
            return f"(({a.expr}) == ({b.expr}))"
        if sa[0] == "range" and sb[0] == "range":
            return f"(({a.expr}).lo == ({b.expr}).lo && ({a.expr}).hi == ({b.expr}).hi)"
        if sa[0] == "rstruct" and sb[0] == "rstruct":
            if sa[1] != sb[1]:
                return "0"
            st = self.structs[sa[1]]
            return self.call_fn(f"sa_eq_{self.mangle(sa)}", BOOL, [a, b], lambda: "return " + (
                " && ".join(self.eq(CVal(f"a0.{f}", self.field_shape(st, f)), CVal(f"a1.{f}", self.field_shape(st, f)))
                            for f, _ in st.fields) or "1") + ";").expr
        if sa[0] == "cstruct" and sb[0] == "cstruct" and sa[1].name == sb[1].name:
            st = sa[1]
            fn = f"sa_eq_{self.mangle(sa)}{'_same' if same_run else ''}"
            return self.call_fn(fn, BOOL, [a, b], lambda: "return " + (
                " && ".join(self.eq(CVal(f"a0.{f}", c_shape_of_ctype(ft)), CVal(f"a1.{f}", c_shape_of_ctype(ft)),
                                    same_run) for f, ft in st.fields) or "1") + ";").expr
        if sa[0] == "ptr" or sb[0] == "ptr":
            raise TranslationGap("C pointers compare only within one run (Frame)")
        raise TranslationGap(f"cannot compare {sa[0]} with {sb[0]}")

    # ------------------------------------------------------------ terms
    def tr(self, t, state=None) -> CVal:
        if type(t).__name__ in ("CStr", "StrN"):     # W1-dsl string views read memory: Pre/Post here
            return self._string(t, state)
        r = self._ext_first(t, state)
        if r is not None:
            return CVal(r, self.shape_of_type(self.type_of(t), isinstance(t, dsl.Pred)))
        if isinstance(t, dsl.Pred):
            return CVal(self.pred(t, state), BOOL)
        if isinstance(t, dsl.Var):
            if t.name not in self.vars:
                raise TranslationGap(f"unknown variable {t.name}")
            e, ct = self.vars[t.name]
            return CVal(e, c_shape_of_ctype(ct))
        if isinstance(t, dsl.Const):
            if isinstance(t.ty, (CInt, RInt)):
                return CVal(c_lit(t.value, t.ty.bits, t.ty.signed), int_shape(t.ty.bits, t.ty.signed))
            if isinstance(t.ty, TAny):
                return CVal(str(t.value), LIT, t.value)
            raise TranslationGap(f"constant of type {t.ty}")
        if isinstance(t, dsl.Cast):
            v = self.tr(t.e, state)
            if v.shape[0] == "seq":
                if not isinstance(t.ty, RSlice):
                    raise TranslationGap("sequence cast to a non-slice")
                s = ("seq", t.ty.elem.bits, t.ty.elem.signed, v.shape[3])
                et = int_ctype(t.ty.elem.bits, t.ty.elem.signed)
                return CVal(f"(({self.cname(s)}){{ (const {et} *)({v.expr}).p, ({v.expr}).len }})", s)
            if not isinstance(t.ty, (RInt, CInt)):
                raise TranslationGap(f"cast to {t.ty}")
            return self.convert(v, t.ty.bits, t.ty.signed)
        if isinstance(t, dsl.Arith):
            a, b = self.pair(self.tr(t.a, state), self.tr(t.b, state))
            if a.shape[0] != "int" or b.shape[0] != "int":
                raise TranslationGap("arithmetic on non-integers")
            if b.shape != a.shape:
                b = self.convert(b, a.shape[1], a.shape[2])
            ut, rt = int_ctype(a.shape[1], False), int_ctype(a.shape[1], a.shape[2])
            if t.op not in ("+", "-"):
                raise TranslationGap(f"operator {t.op}")
            return CVal(f"(({rt})(({ut})({a.expr}) {t.op} ({ut})({b.expr})))", a.shape)
        if isinstance(t, dsl.Tuple):
            items = [self.concrete(self.tr(i, state)) for i in t.items]
            s = ("tup", tuple(i.shape for i in items))
            return CVal(f"(({self.cname(s)}){{ {', '.join(i.expr for i in items)} }})", s)
        if isinstance(t, dsl.Field):
            return self._field(t, state)
        if isinstance(t, dsl.StructLit):
            st = self.structs.get(t.name)
            if st is None:
                raise TranslationGap(f"unknown Rust struct {t.name}")
            given = dict(t.fields)
            vals = []
            for f, _ in st.fields:
                v = self.tr(given[f], state)
                vals.append(f".{f} = {self.coerce(v, self.field_shape(st, f)).expr}")
            s = ("rstruct", t.name)
            return CVal(f"(({self.cname(s)}){{ {', '.join(vals)} }})", s)
        if isinstance(t, dsl.Deref):
            p = self._ptr(self.tr(t.e, state))
            self.require(self.valid(p, "1", state), f"{dsl.pretty(t)} must be a valid location")
            elem = p.shape[1].elem
            q = self.mem(p.expr, state, _const(elem))
            return CVal(f"(*{q})", c_shape_of_ctype(elem))
        if isinstance(t, dsl.Offset):
            p = self._ptr(self.tr(t.p, state))
            k = self.as_u64(self.tr(t.k, state))
            return CVal(f"(({c_spelling(p.shape[1])})({p.expr}) + {k})", p.shape)
        if isinstance(t, (dsl.Slice, dsl.SliceMut, dsl.Prefix, dsl.VecView)):
            p = self._ptr(self.tr(t.p, state))
            elem = p.shape[1].elem
            if not isinstance(elem, CInt):
                raise TranslationGap(f"{type(t).__name__} over {elem}")
            n = self.as_u64(self.tr(t.len if isinstance(t, dsl.VecView) else t.n, state))
            self.require(self.valid(p, n, state), f"{dsl.pretty(t)} must lie inside a valid region")
            if isinstance(t, dsl.VecView) and t.cap is not None:
                cap = self.as_u64(self.tr(t.cap, state))
                self.require(f"({n} <= {cap} && {self.valid(p, cap, state)})",
                             f"{dsl.pretty(t)}: len <= cap and storage for cap elements")
            s = ("seq", elem.bits, elem.signed, "seq")
            et = int_ctype(elem.bits, elem.signed)
            q = self.mem(p.expr, state, _const(elem))
            return CVal(f"(({self.cname(s)}){{ (const {et} *){q}, {n} }})", s)
        if isinstance(t, (dsl.SumOf, dsl.Strip, dsl.CountOf, dsl.SetOf, dsl.SortedOf, dsl.Reverse, dsl.Push,
                          dsl.Init)):
            s = self.tr(t.s, state)
            if s.shape[0] != "seq" or s.shape[3] != "seq":
                raise TranslationGap(f"{dsl.pretty(t)}: not a sequence")
            tg = tag(s.shape[1], s.shape[2])
            et = int_ctype(s.shape[1], s.shape[2])
            if isinstance(t, dsl.SumOf):
                return self.call_fn(f"sa_sum_v_{tg}", int_shape(128, True), [s],
                                    lambda: f"return sa_sum_{tg}(a0.p, a0.len);")
            if isinstance(t, dsl.Strip):
                return CVal(f"sa_rt_strip_{tg}({s.expr})", s.shape)
            if isinstance(t, dsl.SetOf):
                return CVal(s.expr, s.shape[:3] + ("set",))
            if isinstance(t, dsl.SortedOf):
                return CVal(s.expr, s.shape[:3] + ("mset",))
            if isinstance(t, dsl.Reverse):
                return CVal(f"sa_rt_reverse_{tg}({s.expr})", s.shape)
            if isinstance(t, dsl.Init):
                return CVal(f"sa_rt_init_{tg}({s.expr})", s.shape)
            x = self.convert(self.tr(t.v if isinstance(t, dsl.CountOf) else t.x, state), s.shape[1], s.shape[2])
            if isinstance(t, dsl.Push):
                return CVal(f"sa_rt_push_{tg}({s.expr}, {x.expr})", s.shape)
            return self.call_fn(f"sa_count_v_{tg}", int_shape(64, False), [s, CVal(x.expr, x.shape)],
                                lambda: f"return (uint64_t)sa_count_{tg}(a0.p, a0.len, ({et})a1);")
        if isinstance(t, dsl.Len):
            v = self.tr(t.s, state)
            if v.shape[0] != "seq":
                raise TranslationGap(f"{dsl.pretty(t)}: not a sequence")
            return CVal(f"((uint64_t)({v.expr}).len)", int_shape(64, False))
        if isinstance(t, dsl.Unwrap):
            v = self.tr(t.e, state)
            if v.shape[0] == "opt" and v.shape[1] is not None:
                self.require(f"({v.expr}).some", f"{dsl.pretty(t)}: unwrap of None")
                return CVal(f"({v.expr}).val", v.shape[1])
            if v.shape[0] == "res" and v.shape[1] is not None:
                self.require(f"({v.expr}).ok", f"{dsl.pretty(t)}: unwrap of Err")
                return CVal(f"({v.expr}).okv", v.shape[1])
            raise TranslationGap(f"{dsl.pretty(t)}: not an Option / Result")
        if isinstance(t, dsl.Range):
            lo, hi = self.as_u64(self.tr(t.lo, state)), self.as_u64(self.tr(t.hi, state))
            return CVal(f"((sa_range){{ {lo}, {hi} }})", RANGE)
        if isinstance(t, dsl.OptionIf):
            c = self.pred(t.p, state)
            v = self.concrete(self.guarded(c, lambda: self.tr(t.e, state)))
            s = ("opt", v.shape)
            n = self.cname(s)
            return CVal(f"(({c}) ? (({n}){{ 1, {v.expr} }}) : (({n}){{ 0 }}))", s)
        if isinstance(t, dsl.ResultIf):
            c = self.pred(t.p, state)
            ok = self.concrete(self.guarded(c, lambda: self.tr(t.ok, state)))
            err = self.concrete(self.guarded(f"!({c})", lambda: self.tr(t.err, state)))
            s = ("res", ok.shape, err.shape)
            n = self.cname(s)
            return CVal(f"(({c}) ? (({n}){{ .ok = 1, .okv = {ok.expr} }}) : (({n}){{ .ok = 0, .errv = {err.expr} }}))", s)
        if isinstance(t, dsl.Return):
            if self.ret is None:
                raise TranslationGap("Return outside gamma")
            e, ct = self.ret
            return CVal(e, c_shape_of_ctype(ct))
        if isinstance(t, dsl.Pre):
            return self.tr(t.e, "pre")
        if isinstance(t, dsl.Post):
            return self.tr(t.e, "post")
        if isinstance(t, dsl.SomeT):
            v = self.concrete(self.tr(t.e, state))
            s = ("opt", v.shape)
            return CVal(f"(({self.cname(s)}){{ 1, {v.expr} }})", s)
        if isinstance(t, dsl.NoneT):
            s = ("opt", None)
            return CVal(f"(({self.cname(s)}){{ 0 }})", s)
        if isinstance(t, dsl.OkT):
            v = self.concrete(self.tr(t.e, state))
            s = ("res", v.shape, None)
            return CVal(f"(({self.cname(s)}){{ .ok = 1, .okv = {v.expr} }})", s)
        if isinstance(t, dsl.ErrT):
            v = self.concrete(self.tr(t.e, state))
            s = ("res", None, v.shape)
            return CVal(f"(({self.cname(s)}){{ .ok = 0, .errv = {v.expr} }})", s)
        if isinstance(t, dsl.If):
            c = self.pred(t.p, state)
            a = self.guarded(c, lambda: self.tr(t.a, state))
            b = self.guarded(f"!({c})", lambda: self.tr(t.b, state))
            a, b = self.unify(a, b)
            return CVal(f"(({c}) ? ({a.expr}) : ({b.expr}))", a.shape, None)
        if isinstance(t, dsl.Unit):
            return CVal("((sa_unit){ 0 })", UNIT)
        raise TranslationGap(f"no C translation for {dsl.pretty(t) if _printable(t) else type(t).__name__}")

    def _ext_first(self, t, state):
        saved, self._state = self._state, state
        try:
            return _ext(t, self)
        finally:
            self._state = saved

    def _string(self, t, state) -> CVal:
        """CStr(p): the bytes before the first NUL at p; StrN(p, n): the n bytes at p (W1-dsl), as
        `struct seq_u8` views, read in `state` like Slice."""
        p = self._ptr(self.tr(t.p, state))
        s = ("seq", 8, False, "seq")
        if type(t).__name__ == "CStr":
            q = self.mem(p.expr, state, "const char")
            self.require(f"sa_rt_cstr_valid({q})", f"{dsl.pretty(t)} must be a NUL-terminated string in a valid region")
            return CVal(f"((struct seq_u8){{ (const uint8_t *){q}, strlen({q}) }})", s)
        n = self.as_u64(self.tr(t.n, state))
        q = self.mem(p.expr, state, "const char")
        self.require(f"sa_rt_valid({q}, {n}, 1)", f"{dsl.pretty(t)} must lie inside a valid region")
        return CVal(f"((struct seq_u8){{ (const uint8_t *){q}, {n} }})", s)

    def _ptr(self, v: CVal) -> CVal:
        if v.shape[0] != "ptr":
            raise TranslationGap(f"expected a pointer, got {v.shape[0]}")
        return v

    def _field(self, t: dsl.Field, state) -> CVal:
        v = self.tr(t.e, state)
        if isinstance(t.index, int):
            if v.shape[0] != "tup":
                raise TranslationGap("tuple projection of a non-tuple")
            return CVal(f"({v.expr}).f{t.index}", v.shape[1][t.index])
        if v.shape[0] == "ptr" and isinstance(v.shape[1].elem, CStruct):    # p.f through a struct pointer
            self.require(self.valid(v, "1", state), f"{dsl.pretty(t)} must be a valid location")
            st = v.shape[1].elem
            q = self.mem(v.expr, state, _const(st))
            return CVal(f"({q})->{t.index}", c_shape_of_ctype(st.field(t.index)))
        if v.shape[0] == "cstruct":
            return CVal(f"({v.expr}).{t.index}", c_shape_of_ctype(v.shape[1].field(t.index)))
        if v.shape[0] == "rstruct":
            return CVal(f"({v.expr}).{t.index}", self.field_shape(self.structs[v.shape[1]], t.index))
        raise TranslationGap(f"field access on a {v.shape[0]}")

    # ------------------------------------------------------------ predicates
    def pred(self, p, state) -> str:
        r = self._ext_first(p, state)
        if r is not None:
            return f"(!!({r}))"
        if isinstance(p, dsl.Cmp):
            a, b = self.tr(p.a, state), self.tr(p.b, state)
            if a.shape[0] in ("lit", "int") and b.shape[0] in ("lit", "int"):
                a, b = self.pair(a, b)
                if b.shape != a.shape:      # (the type checker rejects mixed widths; val_eq converts)
                    b = self.convert(b, a.shape[1], a.shape[2])
                return f"(({a.expr}) {p.op} ({b.expr}))"
            if p.op == "==":
                return self.eq(a, b)
            if p.op == "!=":
                return f"(!{self.eq(a, b)})"
            raise TranslationGap(f"ordering comparison on non-integers: {dsl.pretty(p)}")
        if isinstance(p, dsl.NonNull):
            v = self._ptr(self.tr(p.e, state))
            if isinstance(v.shape[1].elem, CVoid):
                raise TranslationGap("NonNull of an opaque void* context")
            return f"(({v.expr}) != 0)"
        if isinstance(p, (dsl.ValidRegion, dsl.ValidCapacity)):
            v = self._ptr(self.tr(p.p, state))
            n = self.as_u64(self.tr(p.n if isinstance(p, dsl.ValidRegion) else p.cap, state))
            return self.valid(v, n, state)
        if isinstance(p, dsl.Disjoint):
            (p1, n1), (p2, n2) = p.r1, p.r2
            a, b = self._ptr(self.tr(p1, state)), self._ptr(self.tr(p2, state))
            x, y = self.as_u64(self.tr(n1, state)), self.as_u64(self.tr(n2, state))
            ea, eb = c_spelling(a.shape[1].elem), c_spelling(b.shape[1].elem)
            return f"sa_rt_disjoint({a.expr}, {x}, sizeof({ea}), {b.expr}, {y}, sizeof({eb}))"
        if isinstance(p, dsl.Frame):
            return self.eq(self.tr(p.e, "pre"), self.tr(p.e, "post"), same_run=True)
        if isinstance(p, dsl.FrameOutside):
            v = self._ptr(self.tr(p.p, "pre"))
            elem = v.shape[1].elem
            if not isinstance(elem, CInt):
                raise TranslationGap("FrameOutside over a struct region")
            n = self.as_u64(self.tr(p.n, "pre"))
            self.uses_pre = True
            et = int_ctype(elem.bits, elem.signed)
            return (f"sa_rt_frame_outside_{tag(elem.bits, elem.signed)}((const {et} *)({v.expr}), "
                    f"(const {et} *)sa_pre({v.expr}), {n})")
        if isinstance(p, dsl.And):
            return "(" + " && ".join(self.pred(q, state) for q in p.ps) + ")" if p.ps else "1"
        if isinstance(p, dsl.Or):
            return "(" + " || ".join(self.pred(q, state) for q in p.ps) + ")" if p.ps else "0"
        if isinstance(p, dsl.Not):
            return f"(!{self.pred(p.p, state)})"
        if isinstance(p, dsl.Implies):
            a = self.pred(p.a, state)
            return f"(!{a} || {self.guarded(a, lambda: self.pred(p.b, state))})"
        if isinstance(p, dsl.TrueP):
            return "1"
        if isinstance(p, dsl.IsSome):
            v = self.tr(p.e, state)
            if v.shape[0] not in ("opt", "res"):
                raise TranslationGap(f"{dsl.pretty(p)}: not an Option / Result")
            return f"(({v.expr}).{'some' if v.shape[0] == 'opt' else 'ok'})"
        raise TranslationGap(f"no C translation for predicate {dsl.pretty(p) if _printable(p) else type(p).__name__}")


def _const(elem) -> str:
    s = c_spelling(elem)
    return s if s.startswith("const ") else f"const {s}"


def _more_specific(a, b) -> bool:
    """Is shape a at least as specific as b (b can be coerced to a)?"""
    if a[0] == "opt" and b[0] == "opt":
        return b[1] is None or a[1] is not None
    if a[0] == "res" and b[0] == "res":
        return all(y is None or x is not None for x, y in zip(a[1:], b[1:]))
    return True


def _printable(t) -> bool:
    try:
        dsl.pretty(t)
        return True
    except TypeError:
        return False


def _ext_module():
    if importlib.util.find_spec("semadapt.cbmc.translate_ext") is None:
        return None
    from . import translate_ext
    return translate_ext


def _ext(t, ctx) -> str | None:
    """The W1-dsl extension hook: semadapt.cbmc.translate_ext.translate_ext(term, ctx) if present,
    the C expression of `t`, or None when the core translates it."""
    m = _ext_module()
    return None if m is None else m.translate_ext(t, ctx)


def _ext_ctype(t, ctx) -> str | None:
    m = _ext_module()
    f = getattr(m, "ctype_ext", None) if m is not None else None
    return None if f is None else f(t, ctx)

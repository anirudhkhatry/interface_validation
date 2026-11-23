"""Typed adapter DSL: M = (D, alpha, gamma).

One term language covers the three syntactic classes of the plan:

* E-terms (input/state terms, evaluated in the C pre-state for alpha),
* P-terms (predicates, used for the domain D and for transition obligations),
* O-terms (transition/output terms, may mention `Return`, `Pre(E)`, `Post(E)`).

The type checker enforces which constructs are legal in which context, so an
O-term such as `Return` cannot leak into alpha and gamma cannot read memory
without saying whether it means the pre- or the post-state.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .types import (CFunPtr, CInt, CPtr, CStruct, CVoid, RBool, RClosure, ROption, RRange, RRef,
                    RResult, RSlice, RStruct, RTuple, RUnit, RVec, TAny, Type, compatible, is_int,
                    rust_of, strip_ref, unify, R_USIZE, RInt, RSet, RChar, RFieldlessEnum, RFloat, RStr)


class Term:
    def __str__(self):
        return pretty(self)

    def children(self) -> tuple:
        return tuple(_terms_in(tuple(self.__dict__.values())))


def _terms_in(v):
    """Terms directly inside `v`, descending through (nested) tuples."""
    if isinstance(v, Term):
        yield v
    elif isinstance(v, tuple):
        for x in v:
            yield from _terms_in(x)


class Pred(Term):
    pass


# ----------------------------------------------------------------- E-terms


@dataclass(frozen=True, eq=True)
class Var(Term):
    name: str


@dataclass(frozen=True, eq=True)
class Const(Term):
    value: int
    ty: Type


@dataclass(frozen=True, eq=True)
class Cast(Term):
    e: Term
    ty: Type


@dataclass(frozen=True, eq=True)
class Arith(Term):
    """Binary arithmetic. Integers: `+ - * / % << >> & | ^`, exact bit-vector operations of the
    operands' type (wrapping, no C undefined behaviour; see `ARITH_OPS`). Floats: `+ - * / %`."""
    op: str
    a: Term
    b: Term


ARITH_OPS = ("+", "-", "*", "/", "%", "<<", ">>", "&", "|", "^")
INT_ONLY_OPS = ("<<", ">>", "&", "|", "^")


@dataclass(frozen=True, eq=True)
class FloatConst(Term):
    """A float literal `1.5`, `2e-3`, `0.5f32`; `ty` = RFloat(None) when unsuffixed."""
    value: float
    ty: Type = RFloat(None)


@dataclass(frozen=True, eq=True)
class CharOf(Term):
    """`CharOf(e)`: the Rust `char` with code point `e` (an integer); defined only when `e` is a
    Unicode scalar value (side condition)."""
    e: Term


@dataclass(frozen=True, eq=True)
class CStr(Term):
    """`CStr(p)`: the bytes of the NUL-terminated C string at `p` (without the NUL), as `&str` /
    `String`. Defined only when a NUL lies inside p's valid region."""
    p: Term


@dataclass(frozen=True, eq=True)
class StrN(Term):
    """`StrN(p, n)`: the `n` bytes at `p` (a length-carrying C string), as `&str` / `String`."""
    p: Term
    n: Term


@dataclass(frozen=True, eq=True)
class EnumOf(Term):
    """`EnumOf(Name, e)`: the variant of the fieldless enum `Name` whose discriminant is the
    integer `e`; defined only when `e` is one of the declared discriminants (side condition).
    `discs`: the declared discriminants, filled in by the parser from the `types` text."""
    name: str
    e: Term
    discs: tuple | None = field(default=None, compare=False, hash=False)


@dataclass(frozen=True, eq=True)
class EnumVariant(Term):
    """`Name::Variant`, a variant of a declared fieldless enum (`disc` filled in by the parser)."""
    name: str
    variant: str
    disc: int | None = field(default=None, compare=False, hash=False)


@dataclass(frozen=True, eq=True)
class EmptyVec(Term):
    """`EmptyVec`: the empty `Vec` (`Vec::new()`), of any element type."""


@dataclass(frozen=True, eq=True)
class NullOr(Term):
    """`NullOr(p, e)`: `None` if the pointer `p` is NULL, else `Some(e)` (`e` evaluated only then);
    the usual image of a nullable C pointer as `Option<T>` / `Option<Box<T>>`."""
    p: Term
    e: Term


@dataclass(frozen=True, eq=True)
class Tuple(Term):
    items: tuple


@dataclass(frozen=True, eq=True)
class Field(Term):
    """Tuple projection (int index) or struct field access (str index)."""
    e: Term
    index: int | str


@dataclass(frozen=True, eq=True)
class StructLit(Term):
    """A Rust struct value built from mapping terms: `Person { age: r.age, name: r.name }`."""
    name: str
    fields: tuple  # ((field name, Term), ...)


@dataclass(frozen=True, eq=True)
class Deref(Term):
    e: Term


@dataclass(frozen=True, eq=True)
class Offset(Term):
    p: Term
    k: Term


@dataclass(frozen=True, eq=True)
class Slice(Term):
    p: Term
    n: Term


@dataclass(frozen=True, eq=True)
class SliceMut(Term):
    p: Term
    n: Term


@dataclass(frozen=True, eq=True)
class Prefix(Term):
    p: Term
    n: Term


@dataclass(frozen=True, eq=True)
class SumOf(Term):
    """Sum of a sequence's elements, exact (as i128). `Sum(s)`."""
    s: Term


@dataclass(frozen=True, eq=True)
class Strip(Term):
    """The sequence without its leading zeros (all of it if every element is 0). `Strip(s)`."""
    s: Term


@dataclass(frozen=True, eq=True)
class CountOf(Term):
    """Number of positions of `s` holding `v`, as usize. `Count(s, v)`."""
    s: Term
    v: Term


@dataclass(frozen=True, eq=True)
class SetOf(Term):
    """The set of a sequence's elements (order and multiplicity erased): HashSet / BTreeSet. `Set(s)`."""
    s: Term


@dataclass(frozen=True, eq=True)
class SortedOf(Term):
    """The sequence's elements in ascending order, as a Vec: equal iff permutations (a multiset). `Sorted(s)`."""
    s: Term


@dataclass(frozen=True, eq=True)
class Reverse(Term):
    """The sequence in reverse order. `Reverse(s)` (M4: conversions such as digit order)."""
    s: Term


@dataclass(frozen=True, eq=True)
class Push(Term):
    """The sequence with `x` appended. `Push(s, x)` (e.g. re-adding a 0 terminator)."""
    s: Term
    x: Term


@dataclass(frozen=True, eq=True)
class Init(Term):
    """The sequence without its last element (empty stays empty). `Init(s)`."""
    s: Term


@dataclass(frozen=True, eq=True)
class Len(Term):
    """Length of a sequence, as usize. `Len(s)` (final decoders, plan M6)."""
    s: Term


@dataclass(frozen=True, eq=True)
class Unwrap(Term):
    """The payload of `Some(v)` / `Ok(v)`. `Unwrap(o)` (final decoders over Rust results, plan M6)."""
    e: Term


@dataclass(frozen=True, eq=True)
class Range(Term):
    lo: Term
    hi: Term


@dataclass(frozen=True, eq=True)
class OptionIf(Term):
    p: Pred
    e: Term


@dataclass(frozen=True, eq=True)
class ResultIf(Term):
    p: Pred
    ok: Term
    err: Term


@dataclass(frozen=True, eq=True)
class VecView(Term):
    p: Term
    len: Term
    cap: Term | None = None


@dataclass(frozen=True, eq=True)
class Closure(Term):
    f: Term
    ctx: Term


@dataclass(frozen=True, eq=True)
class FrozenClosure(Closure):
    """With stateful callbacks: λx. f(x, ctx₀), a closure that calls the callback with the
    context's state at entry every time (its updates are lost). Without: same as Closure."""


@dataclass(frozen=True, eq=True)
class Hole(Term):
    """A placeholder in an adapter skeleton, filled during synthesis."""
    name: str


# ----------------------------------------------------------------- O-terms


@dataclass(frozen=True, eq=True)
class Return(Term):
    pass


@dataclass(frozen=True, eq=True)
class Pre(Term):
    e: Term


@dataclass(frozen=True, eq=True)
class Post(Term):
    e: Term


@dataclass(frozen=True, eq=True)
class SomeT(Term):
    e: Term


@dataclass(frozen=True, eq=True)
class NoneT(Term):
    ty: Type = TAny()


@dataclass(frozen=True, eq=True)
class OkT(Term):
    e: Term


@dataclass(frozen=True, eq=True)
class ErrT(Term):
    e: Term


@dataclass(frozen=True, eq=True)
class If(Term):
    p: Pred
    a: Term
    b: Term


@dataclass(frozen=True, eq=True)
class Unit(Term):
    pass


# -------------------------------------------------------------- predicates


@dataclass(frozen=True, eq=True)
class Cmp(Pred):
    op: str  # == != < <= > >=
    a: Term
    b: Term


@dataclass(frozen=True, eq=True)
class NonNull(Pred):
    e: Term


@dataclass(frozen=True, eq=True)
class ValidRegion(Pred):
    p: Term
    n: Term


@dataclass(frozen=True, eq=True)
class ValidCapacity(Pred):
    p: Term
    cap: Term


@dataclass(frozen=True, eq=True)
class Disjoint(Pred):
    r1: tuple  # (ptr, len)
    r2: tuple


@dataclass(frozen=True, eq=True)
class Frame(Pred):
    e: Term


@dataclass(frozen=True, eq=True)
class FrameOutside(Pred):
    """Memory of the region behind `p` is unchanged outside p[0:n) (cells within the region's size)."""
    p: Term
    n: Term


@dataclass(frozen=True, eq=True)
class And(Pred):
    ps: tuple


@dataclass(frozen=True, eq=True)
class Or(Pred):
    ps: tuple


@dataclass(frozen=True, eq=True)
class Not(Pred):
    p: Pred


@dataclass(frozen=True, eq=True)
class Implies(Pred):
    a: Pred
    b: Pred


@dataclass(frozen=True, eq=True)
class IsSome(Pred):
    """`IsSome(o)`: o is `Some(_)` (or `Ok(_)`) (final decoders over Rust results, plan M6)."""
    e: Term


@dataclass(frozen=True, eq=True)
class TrueP(Pred):
    pass


@dataclass(frozen=True, eq=True)
class FalseP(Pred):
    pass


# ------------------------------------------------------------ conveniences


def ne0(x: str | Term) -> Pred:
    t = Var(x) if isinstance(x, str) else x
    return Cmp("!=", t, Const(0, TAny()))


def eq(a: Term, b: Term) -> Pred:
    return Cmp("==", a, b)


def lit(v: int) -> Const:
    return Const(v, TAny())


# -------------------------------------------------------- pretty printing

_CHAR_ESC = {"\n": "\\n", "\r": "\\r", "\t": "\\t", "\0": "\\0", "\\": "\\\\", "'": "\\'"}


def char_text(code: int) -> str:
    """Rust char literal for a code point: 'a', '\\n', '\\u{e9}'."""
    c = chr(code)
    if c in _CHAR_ESC:
        return f"'{_CHAR_ESC[c]}'"
    if 0x20 <= code < 0x7f:
        return f"'{c}'"
    return f"'\\u{{{code:x}}}'"


def _float_text(value: float, ty) -> str:
    s = repr(float(value))
    if "e" not in s and "." not in s:          # inf / nan have no literal
        raise TypeError(f"no literal for float {value}")
    suffix = f"f{ty.bits}" if isinstance(ty, RFloat) and ty.bits else ""
    return s + suffix

_PREC_ATOM = 10


def pretty(t) -> str:
    if t is None:
        return "_"
    if isinstance(t, Var):
        return t.name
    if isinstance(t, Hole):
        return f"?{t.name}"
    if isinstance(t, Const):
        return char_text(t.value) if isinstance(t.ty, RChar) else str(t.value)
    if isinstance(t, Cast):
        return f"({pretty(t.e)} as {t.ty})"
    if isinstance(t, Arith):
        return f"{pretty(t.a)} {t.op} {pretty(t.b)}"
    if isinstance(t, FloatConst):
        return _float_text(t.value, t.ty)
    if isinstance(t, CharOf):
        return f"CharOf({pretty(t.e)})"
    if isinstance(t, CStr):
        return f"CStr({pretty(t.p)})"
    if isinstance(t, StrN):
        return f"StrN({pretty(t.p)}, {pretty(t.n)})"
    if isinstance(t, EnumOf):
        return f"EnumOf({t.name}, {pretty(t.e)})"
    if isinstance(t, EnumVariant):
        return f"{t.name}::{t.variant}"
    if isinstance(t, EmptyVec):
        return "EmptyVec"
    if isinstance(t, NullOr):
        return f"NullOr({pretty(t.p)}, {pretty(t.e)})"
    if isinstance(t, FalseP):
        return "false"
    if isinstance(t, Tuple):
        return f"({', '.join(pretty(i) for i in t.items)})"
    if isinstance(t, Field):
        inner = pretty(t.e)
        if isinstance(t.e, (Deref, Arith)):
            inner = f"({inner})"
        return f"{inner}.{t.index}"
    if isinstance(t, StructLit):
        return f"{t.name} {{ " + ", ".join(f"{n}: {pretty(v)}" for n, v in t.fields) + " }"
    if isinstance(t, Deref):
        return f"*{pretty(t.e)}"
    if isinstance(t, Offset):
        return f"({pretty(t.p)} + {pretty(t.k)})"
    if isinstance(t, (Slice, SliceMut, Prefix)):
        return f"{type(t).__name__}({pretty(t.p)}, {pretty(t.n)})"
    if isinstance(t, SumOf):
        return f"Sum({pretty(t.s)})"
    if isinstance(t, Strip):
        return f"Strip({pretty(t.s)})"
    if isinstance(t, CountOf):
        return f"Count({pretty(t.s)}, {pretty(t.v)})"
    if isinstance(t, SetOf):
        return f"Set({pretty(t.s)})"
    if isinstance(t, SortedOf):
        return f"Sorted({pretty(t.s)})"
    if isinstance(t, Reverse):
        return f"Reverse({pretty(t.s)})"
    if isinstance(t, Push):
        return f"Push({pretty(t.s)}, {pretty(t.x)})"
    if isinstance(t, Init):
        return f"Init({pretty(t.s)})"
    if isinstance(t, Range):
        return f"Range({pretty(t.lo)}, {pretty(t.hi)})"
    if isinstance(t, Len):
        return f"Len({pretty(t.s)})"
    if isinstance(t, Unwrap):
        return f"Unwrap({pretty(t.e)})"
    if isinstance(t, IsSome):
        return f"IsSome({pretty(t.e)})"
    if isinstance(t, OptionIf):
        return f"OptionIf({pretty(t.p)}, {pretty(t.e)})"
    if isinstance(t, ResultIf):
        return f"ResultIf({pretty(t.p)}, {pretty(t.ok)}, {pretty(t.err)})"
    if isinstance(t, VecView):
        cap = f", {pretty(t.cap)}" if t.cap is not None else ""
        return f"VecView({pretty(t.p)}, {pretty(t.len)}{cap})"
    if isinstance(t, Closure):
        return f"{type(t).__name__}({pretty(t.f)}, {pretty(t.ctx)})"
    if isinstance(t, Return):
        return "Return"
    if isinstance(t, Pre):
        return f"Pre({pretty(t.e)})"
    if isinstance(t, Post):
        return f"Post({pretty(t.e)})"
    if isinstance(t, SomeT):
        return f"Some({pretty(t.e)})"
    if isinstance(t, NoneT):
        return "None"
    if isinstance(t, OkT):
        return f"Ok({pretty(t.e)})"
    if isinstance(t, ErrT):
        return f"Err({pretty(t.e)})"
    if isinstance(t, If):
        return f"If({pretty(t.p)}, {pretty(t.a)}, {pretty(t.b)})"
    if isinstance(t, Unit):
        return "()"
    if isinstance(t, Cmp):
        return f"{pretty(t.a)} {t.op} {pretty(t.b)}"
    if isinstance(t, NonNull):
        return f"NonNull({pretty(t.e)})"
    if isinstance(t, ValidRegion):
        return f"ValidRegion({pretty(t.p)}, {pretty(t.n)})"
    if isinstance(t, ValidCapacity):
        return f"ValidCapacity({pretty(t.p)}, {pretty(t.cap)})"
    if isinstance(t, Disjoint):
        return f"Disjoint({pretty(t.r1[0])}[0:{pretty(t.r1[1])}], {pretty(t.r2[0])}[0:{pretty(t.r2[1])}])"
    if isinstance(t, Frame):
        return f"Frame({pretty(t.e)})"
    if isinstance(t, FrameOutside):
        return f"FrameOutside({pretty(t.p)}, {pretty(t.n)})"
    if isinstance(t, And):
        return " && ".join(f"({pretty(p)})" if isinstance(p, Or) else pretty(p) for p in t.ps) or "true"
    if isinstance(t, Or):
        return " || ".join(pretty(p) for p in t.ps) or "false"
    if isinstance(t, Not):
        return f"!({pretty(t.p)})"
    if isinstance(t, Implies):
        return f"({pretty(t.a)}) => ({pretty(t.b)})"
    if isinstance(t, TrueP):
        return "true"
    raise TypeError(f"cannot print {t!r}")


def term_size(t) -> int:
    if t is None:
        return 0
    if not isinstance(t, Term):
        return 0
    return 1 + sum(term_size(c) for c in t.children())


def subterms(t):
    if isinstance(t, Term):
        yield t
        for c in t.children():
            yield from subterms(c)


def free_vars(t) -> set[str]:
    return {s.name for s in subterms(t) if isinstance(s, Var)}


def substitute(t, mapping: dict):
    """Replace subterms (by structural equality) according to `mapping`."""
    if t is None or not isinstance(t, Term):
        return t
    if t in mapping:
        return mapping[t]
    def sub(v):
        if isinstance(v, Term):
            return substitute(v, mapping)
        if isinstance(v, tuple):
            return tuple(sub(x) for x in v)
        return v
    return type(t)(**{k: sub(v) for k, v in t.__dict__.items()})


# ------------------------------------------------------------- signatures


@dataclass
class CSig:
    name: str
    params: list  # [(name, Type)]
    ret: Type

    def ptype(self, name):
        return dict(self.params)[name]

    def __str__(self):
        return f"{self.ret} {self.name}({', '.join(f'{t} {n}' for n, t in self.params)})"


@dataclass
class RSig:
    name: str
    params: list  # [(name, Type)]
    ret: Type

    def mut_params(self) -> list[str]:
        return [n for n, t in self.params if is_mut_type(t)]

    def __str__(self):
        return f"fn {self.name}({', '.join(f'{n}: {t}' for n, t in self.params)}) -> {self.ret}"


def is_mut_type(t: Type) -> bool:
    return (isinstance(t, RSlice) and t.mut) or (isinstance(t, RRef) and t.mut)


# --------------------------------------------------------------- adapters


@dataclass
class Adapter:
    """M = (D, alpha, gamma) plus transition obligations (frame conditions).

    alpha:       Rust parameter name -> E-term over the C pre-state/arguments.
    gamma_ret:   O-term giving the expected Rust return value.
    gamma_post:  Rust `&mut` parameter name -> O-term giving its expected post-state.
    obligations: P-terms over C transitions that must hold for gamma to be defined,
                 e.g. `Return == 0 => Frame(*pos)`.
    """
    domain: list
    alpha: dict
    gamma_ret: Term
    gamma_post: dict = field(default_factory=dict)
    obligations: list = field(default_factory=list)
    evidence: dict = field(default_factory=dict)  # component -> [str]

    def key(self):
        return (tuple(self.domain), tuple(self.alpha.items()), self.gamma_ret,
                tuple(self.gamma_post.items()), tuple(self.obligations))

    def __hash__(self):
        return hash(self.key())

    def __eq__(self, other):
        return isinstance(other, Adapter) and self.key() == other.key()

    def pretty(self, evidence: bool = False) -> str:
        lines = ["D     = " + (" && ".join(pretty(p) for p in self.domain) or "true")]
        for k, v in self.alpha.items():
            lines.append(f"alpha.{k} = {pretty(v)}")
        lines.append(f"gamma.ret = {pretty(self.gamma_ret)}")
        for k, v in self.gamma_post.items():
            lines.append(f"gamma.post.{k} = {pretty(v)}")
        for o in self.obligations:
            lines.append(f"oblig  {pretty(o)}")
        if evidence:
            for comp, ev in self.evidence.items():
                for e in ev:
                    lines.append(f"  [{comp}] {e}")
        return "\n".join(lines)

    def components(self) -> dict:
        comps = {f"alpha.{k}": v for k, v in self.alpha.items()}
        comps["gamma.ret"] = self.gamma_ret
        comps.update({f"gamma.post.{k}": v for k, v in self.gamma_post.items()})
        return comps

    def replace(self, **kw) -> "Adapter":
        d = dict(domain=list(self.domain), alpha=dict(self.alpha), gamma_ret=self.gamma_ret,
                 gamma_post=dict(self.gamma_post), obligations=list(self.obligations),
                 evidence=dict(self.evidence))
        d.update(kw)
        return Adapter(**d)


# ------------------------------------------------------------ type checker


class AdapterTypeError(Exception):
    pass


MEMORY_READERS = (Deref, Slice, SliceMut, Prefix, VecView, CStr, StrN)


def _intlike(t) -> bool:
    return is_int(t) or isinstance(t, TAny)


def _float(t) -> bool:
    return isinstance(rust_of(t), RFloat)


def _byte_ptr(t) -> bool:
    return isinstance(t, CPtr) and isinstance(t.elem, CInt) and t.elem.bits == 8


class TypeChecker:
    """Checks adapter terms against the C signature and, for components, the Rust signature.

    Modes: 'alpha' (implicit pre-state, no transition terms), 'gamma' (transition terms
    allowed, memory reads must be wrapped in Pre/Post), 'state' (inside Pre/Post).
    """

    def __init__(self, csig: CSig, structs: dict | None = None):
        self.csig = csig
        self.env = dict(csig.params)
        self.structs = structs or {}  # Rust struct name -> RStruct

    def err(self, msg, t):
        raise AdapterTypeError(f"{msg}: {pretty(t)}")

    def check(self, t: Term, mode: str) -> Type:
        if isinstance(t, MEMORY_READERS) and mode == "gamma":
            self.err("memory read in gamma must be under Pre(...) or Post(...)", t)
        if isinstance(t, Pred):
            self.check_pred(t, mode)
            return RBool()
        if isinstance(t, Var):
            if t.name not in self.env:
                self.err("unknown C variable", t)
            return self.env[t.name]
        if isinstance(t, Const):
            return t.ty
        if isinstance(t, Cast):
            have = self.check(t.e, mode)
            if isinstance(have, RSlice) and isinstance(t.ty, RSlice):
                # element reinterpretation at the same width, e.g. C `const char *` as `&[u8]`
                if not (is_int(have.elem) and is_int(t.ty.elem) and have.elem.bits == t.ty.elem.bits
                        and have.mut == t.ty.mut):
                    self.err("slice cast must keep the element width and mutability", t)
                return t.ty
            src, dst = rust_of(have), t.ty
            if isinstance(dst, RChar):            # u8 as char (an 8-bit C char is taken as its byte)
                if not (isinstance(src, RChar) or (is_int(src) and src.bits == 8)):
                    self.err("only 8-bit integers (bytes) cast to char; use CharOf(e) for code points", t)
                return dst
            if isinstance(src, RChar) or isinstance(src, RFieldlessEnum):
                if not is_int(dst):               # char as u32, Enum as i32
                    self.err(f"{src} casts to integer types only", t)
                return dst
            if _float(src) or isinstance(dst, RFloat):
                if not ((_float(src) or _intlike(src)) and (isinstance(dst, RFloat) or is_int(dst))) \
                        or (isinstance(dst, RFloat) and dst.bits is None):
                    self.err("float casts are between integer and float types only", t)
                return dst
            if not _intlike(have) or not _intlike(t.ty):
                self.err("Cast applies to integers (or same-width integer slices) only", t)
            return t.ty
        if isinstance(t, Arith):
            if t.op not in ARITH_OPS:
                self.err(f"unknown arithmetic operator {t.op}", t)
            ta, tb = self.check(t.a, mode), self.check(t.b, mode)
            if _float(ta) or _float(tb):
                fa, fb = rust_of(ta), rust_of(tb)
                if not (_float(ta) and _float(tb) and compatible(fa, fb)):
                    self.err("float arithmetic needs two floats of the same type (write 2.0, not 2)", t)
                if t.op in INT_ONLY_OPS:
                    self.err(f"{t.op} applies to integers only", t)
                return fa if fa.bits else fb
            if not (_intlike(ta) or isinstance(ta, TAny)) or not (_intlike(tb) or isinstance(tb, TAny)):
                self.err("arithmetic on non-integers", t)
            if t.op in ("<<", ">>"):              # the shift amount may have any integer type
                return ta if is_int(ta) else tb
            if is_int(ta) and is_int(tb) and (ta.bits, ta.signed) != (tb.bits, tb.signed):
                self.err("arithmetic on mismatched integer types", t)
            return ta if is_int(ta) else tb
        if isinstance(t, FloatConst):
            return t.ty
        if isinstance(t, CharOf):
            if not _intlike(self.check(t.e, mode)):
                self.err("CharOf needs an integer code point", t)
            return RChar()
        if isinstance(t, (CStr, StrN)):
            if not _byte_ptr(self.check(t.p, mode)):
                self.err(f"{type(t).__name__} needs a pointer to bytes (char / uint8_t)", t)
            if isinstance(t, StrN) and not _intlike(self.check(t.n, mode)):
                self.err("StrN length must be an integer", t)
            return RStr()
        if isinstance(t, (EnumOf, EnumVariant)):
            et = self.structs.get(t.name)
            if not isinstance(et, RFieldlessEnum):
                self.err(f"unknown fieldless enum {t.name} (declare it in types)", t)
            if isinstance(t, EnumVariant):
                if t.variant not in [n for n, _ in et.variants]:
                    self.err(f"{t.name} has no variant {t.variant}", t)
                if t.disc != et.disc(t.variant):
                    self.err(f"{t.name}::{t.variant} was parsed without its declaration", t)
                return et
            if t.discs != et.discs():
                self.err(f"EnumOf({t.name}, ..) was parsed without the enum's declaration", t)
            if not _intlike(self.check(t.e, mode)):
                self.err("EnumOf needs an integer discriminant", t)
            return et
        if isinstance(t, EmptyVec):
            return RVec(TAny())
        if isinstance(t, NullOr):
            if not isinstance(self.check(t.p, mode), CPtr):
                self.err("NullOr needs a pointer", t)
            return ROption(rust_of(self.check(t.e, mode)))
        if isinstance(t, Len):
            st = strip_ref(self.check(t.s, mode))
            if not isinstance(st, (RSlice, RVec, RStr)):
                self.err("Len needs a sequence or a string", t)
            return R_USIZE
        if isinstance(t, Tuple):
            return RTuple(tuple(self.check(i, mode) for i in t.items))
        if isinstance(t, Field):
            tt = self.check(t.e, mode)
            if isinstance(t.index, int):
                if not isinstance(tt, RTuple) or not 0 <= t.index < len(tt.items):
                    self.err("bad field projection", t)
                return tt.items[t.index]
            if isinstance(tt, CPtr) and isinstance(tt.elem, CStruct):
                if mode == "gamma":
                    self.err("memory read in gamma must be under Pre(...) or Post(...)", t)
                tt = tt.elem  # p.f through a struct pointer reads memory, like (*p).f
            tt = strip_ref(tt)
            if not isinstance(tt, (CStruct, RStruct)):
                self.err("field access on a non-struct", t)
            try:
                return tt.field(t.index)
            except KeyError:
                self.err(f"{tt} has no field {t.index}", t)
        if isinstance(t, StructLit):
            st = self.structs.get(t.name)
            if st is None:
                self.err(f"unknown Rust struct {t.name}", t)
            given = [n for n, _ in t.fields]
            if sorted(given) != sorted(n for n, _ in st.fields) or len(set(given)) != len(given):
                self.err(f"{t.name} literal must initialise exactly the fields {[n for n, _ in st.fields]}", t)
            for n, v in t.fields:
                have = self.check(v, mode)
                if isinstance(v, Const) and isinstance(have, TAny) and not is_int(strip_ref(st.field(n))):
                    self.err(f"field {n}: an integer literal cannot initialise a {st.field(n)}", t)
                if not compatible(rust_of(have), st.field(n)):
                    self.err(f"field {n}: {have} does not match {st.field(n)}", t)
            return st
        if isinstance(t, Deref):
            pt = self.check(t.e, mode)
            if not isinstance(pt, CPtr) or isinstance(pt.elem, CVoid):
                self.err("Deref of non-pointer (or void*)", t)
            return pt.elem
        if isinstance(t, Offset):
            pt, kt = self.check(t.p, mode), self.check(t.k, mode)
            if not isinstance(pt, CPtr) or not _intlike(kt):
                self.err("Offset needs (pointer, integer)", t)
            return pt
        if isinstance(t, (Slice, SliceMut, Prefix)):
            pt, nt = self.check(t.p, mode), self.check(t.n, mode)
            if not isinstance(pt, CPtr) or not isinstance(pt.elem, CInt):
                self.err(f"{type(t).__name__} needs a pointer to integers", t)
            if not _intlike(nt):
                self.err(f"{type(t).__name__} length must be an integer", t)
            if isinstance(t, SliceMut) and pt.const:
                self.err("SliceMut over a const pointer (would create &mut from const)", t)
            return RSlice(rust_of(pt.elem), isinstance(t, SliceMut))
        if isinstance(t, VecView):
            pt, lt = self.check(t.p, mode), self.check(t.len, mode)
            if not isinstance(pt, CPtr) or not isinstance(pt.elem, CInt):
                self.err("VecView needs a pointer to integers", t)
            if not _intlike(lt) or (t.cap is not None and not _intlike(self.check(t.cap, mode))):
                self.err("VecView length/capacity must be integers", t)
            return RVec(rust_of(pt.elem))
        if isinstance(t, (SumOf, Strip, CountOf, SetOf, SortedOf)):
            st = strip_ref(self.check(t.s, mode))
            if not isinstance(st, (RSlice, RVec)) or not is_int(st.elem):
                self.err(f"{type(t).__name__} needs a sequence of integers", t)
            if isinstance(t, SumOf):
                return RInt(128, True)
            if isinstance(t, Strip):
                return st
            if isinstance(t, SetOf):
                return RSet(st.elem)
            if isinstance(t, SortedOf):
                return RVec(st.elem)
            vt = self.check(t.v, mode)
            if not (isinstance(vt, TAny) or (_intlike(vt) and compatible(rust_of(vt), st.elem))):
                self.err("Count value must have the element type", t)
            return R_USIZE
        if isinstance(t, (Reverse, Push, Init)):
            st = strip_ref(self.check(t.s, mode))
            if not isinstance(st, (RSlice, RVec)) or not is_int(st.elem):
                self.err(f"{type(t).__name__} needs a sequence of integers", t)
            if isinstance(t, Push):
                xt = self.check(t.x, mode)
                if not (isinstance(xt, TAny) or (_intlike(xt) and compatible(rust_of(xt), st.elem))):
                    self.err("Push value must have the element type", t)
            return st
        if isinstance(t, Range):
            lo, hi = self.check(t.lo, mode), self.check(t.hi, mode)
            if not _intlike(lo) or not _intlike(hi):
                self.err("Range bounds must be integers", t)
            return RRange(R_USIZE)
        if isinstance(t, OptionIf):
            self.check_pred(t.p, mode)
            return ROption(rust_of(self.check(t.e, mode)))
        if isinstance(t, ResultIf):
            self.check_pred(t.p, mode)
            return RResult(rust_of(self.check(t.ok, mode)), rust_of(self.check(t.err, mode)))
        if isinstance(t, Closure):
            ft, ct = self.check(t.f, mode), self.check(t.ctx, mode)
            if not isinstance(ft, CFunPtr):
                self.err("Closure needs a function pointer", t)
            if not (isinstance(ct, CPtr) and isinstance(ct.elem, CVoid)):
                self.err("Closure context must be void*", t)
            if not ft.params or ft.params[-1] != ct:
                self.err("callback's last parameter must be the context type", t)
            return RClosure(tuple(rust_of(p) for p in ft.params[:-1]), rust_of(ft.ret))
        if isinstance(t, Return):
            if mode not in ("gamma", "state"):   # inside Pre/Post too: Post(VecView(Return.data, Return.len)), Post(Slice(out, Return))
                self.err("Return is only meaningful in gamma", t)
            return self.csig.ret
        if isinstance(t, (Pre, Post)):
            if mode != "gamma":
                self.err("Pre/Post only allowed (unnested) in gamma", t)
            return self.check(t.e, "state")
        if isinstance(t, SomeT):
            return ROption(rust_of(self.check(t.e, mode)))
        if isinstance(t, NoneT):
            return ROption(t.ty)
        if isinstance(t, OkT):
            return RResult(rust_of(self.check(t.e, mode)), TAny())
        if isinstance(t, ErrT):
            return RResult(TAny(), rust_of(self.check(t.e, mode)))
        if isinstance(t, If):
            self.check_pred(t.p, mode)
            ta, tb = self.check(t.a, mode), self.check(t.b, mode)
            u = unify(rust_of(ta), rust_of(tb))
            if u is None:
                self.err(f"If branches have incompatible types {ta} / {tb}", t)
            return u
        if isinstance(t, Unit):
            return RUnit()
        self.err("unknown term", t)

    def check_pred(self, p: Pred, mode: str):
        if not isinstance(p, Pred):
            self.err("expected a predicate", p)
        if isinstance(p, Cmp):
            ta, tb = self.check(p.a, mode), self.check(p.b, mode)
            if (_float(ta) and isinstance(p.b, Const)) or (_float(tb) and isinstance(p.a, Const)):
                self.err("comparison of a float with an integer literal (write 2.0, not 2)", p)
            if isinstance(ta, TAny) or isinstance(tb, TAny):
                return
            if _intlike(ta) and _intlike(tb):
                if (ta.bits, ta.signed) != (tb.bits, tb.signed):
                    self.err("comparison of mismatched integer types", p)
                return
            if _float(ta) or _float(tb):          # IEEE comparisons (NaN: all false but !=)
                if not (_float(ta) and _float(tb) and compatible(rust_of(ta), rust_of(tb))):
                    self.err("comparison of a float with a non-float or another float type", p)
                return
            if isinstance(ta, RChar) and isinstance(tb, RChar):
                return                             # chars are ordered by code point
            if p.op in ("==", "!=") and compatible(rust_of(ta), rust_of(tb)):
                return
            sa, sb = strip_ref(ta), strip_ref(tb)       # slice vs Vec contents (e.g. Post(..) == Sorted(..))
            if p.op in ("==", "!=") and isinstance(sa, (RSlice, RVec)) and isinstance(sb, (RSlice, RVec)) \
                    and compatible(sa.elem, sb.elem):
                return
            self.err("ill-typed comparison", p)
        elif isinstance(p, NonNull):
            if not isinstance(self.check(p.e, mode), CPtr):
                self.err("NonNull of non-pointer", p)
        elif isinstance(p, (ValidRegion, ValidCapacity)):
            n = p.n if isinstance(p, ValidRegion) else p.cap
            if not isinstance(self.check(p.p, mode), CPtr) or not _intlike(self.check(n, mode)):
                self.err("region predicate needs (pointer, integer)", p)
        elif isinstance(p, Disjoint):
            for ptr, n in (p.r1, p.r2):
                if not isinstance(self.check(ptr, mode), CPtr) or not _intlike(self.check(n, mode)):
                    self.err("Disjoint needs (pointer, integer) regions", p)
        elif isinstance(p, Frame):
            if mode != "gamma":
                self.err("Frame relates pre- and post-state; only allowed in obligations", p)
            self.check(p.e, "state")
        elif isinstance(p, FrameOutside):
            if mode != "gamma":
                self.err("FrameOutside relates pre- and post-state; only allowed in obligations", p)
            if not isinstance(self.check(p.p, "state"), CPtr) or not _intlike(self.check(p.n, "state")):
                self.err("FrameOutside needs (pointer, integer)", p)
        elif isinstance(p, (And, Or)):
            for q in p.ps:
                self.check_pred(q, mode)
        elif isinstance(p, Not):
            self.check_pred(p.p, mode)
        elif isinstance(p, Implies):
            self.check_pred(p.a, mode)
            self.check_pred(p.b, mode)
        elif isinstance(p, (TrueP, FalseP)):
            pass
        else:
            self.err("unknown predicate", p)


def typecheck_adapter(adapter: Adapter, csig: CSig, rsig: RSig, structs: dict | None = None) -> None:
    """Raise AdapterTypeError if the adapter is not a well-typed, legal C->Rust adapter.
    `structs` maps Rust struct names to RStruct (needed for StructLit terms)."""
    tc = TypeChecker(csig, structs)
    for p in adapter.domain:
        tc.check_pred(p, "alpha")
    rparams = dict(rsig.params)
    if set(adapter.alpha) != set(rparams):
        raise AdapterTypeError(f"alpha must define exactly the Rust parameters {list(rparams)}")
    for name, term in adapter.alpha.items():
        want = rparams[name]
        have = tc.check(term, "alpha")
        if not compatible(rust_of(have), want):
            raise AdapterTypeError(f"alpha.{name}: {pretty(term)} has type {have}, Rust expects {want}")
        _check_mutability(term, want, csig, name)
    have = tc.check(adapter.gamma_ret, "gamma")
    if not compatible(rust_of(have), rsig.ret):
        raise AdapterTypeError(f"gamma.ret: {pretty(adapter.gamma_ret)} has type {have}, Rust returns {rsig.ret}")
    if set(adapter.gamma_post) != set(rsig.mut_params()):
        raise AdapterTypeError(f"gamma.post must cover exactly the &mut parameters {rsig.mut_params()}")
    for name, term in adapter.gamma_post.items():
        want = rparams[name]
        have = tc.check(term, "gamma")
        if not compatible(rust_of(have), _post_type(want)):
            raise AdapterTypeError(f"gamma.post.{name}: type {have} does not match {want}")
    for o in adapter.obligations:
        tc.check_pred(o, "gamma")


def _post_type(t: Type) -> Type:
    if isinstance(t, RSlice):
        return RSlice(t.elem, False) if not t.mut else t
    return t


def _check_mutability(term: Term, want: Type, csig: CSig, name: str):
    """Ownership/borrowing legality in the spirit of &inator's interface constraints."""
    if isinstance(want, RSlice) and want.mut and not isinstance(term, SliceMut):
        raise AdapterTypeError(f"alpha.{name}: &mut [T] must be built with SliceMut")
    if isinstance(want, RRef) and want.mut and isinstance(want.inner, RVec):
        if not isinstance(term, VecView):
            raise AdapterTypeError(f"alpha.{name}: &mut Vec<T> must be built with VecView")
        pt = TypeChecker(csig).check(term.p, "alpha")
        if pt.const:
            raise AdapterTypeError(f"alpha.{name}: &mut Vec over const storage")
        if not (isinstance(term.len, Deref) and isinstance(term.len.e, Var)
                and not TypeChecker(csig).check(term.len.e, "alpha").const):
            raise AdapterTypeError(
                f"alpha.{name}: a mutable Vec view needs its length in mutable C memory (*len)")

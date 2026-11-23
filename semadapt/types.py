"""Type language shared by the C side, the Rust side, and the adapter DSL.

C types describe source-function parameters; Rust types describe target
parameters and the abstract values that adapter terms construct.
"""
from __future__ import annotations

from dataclasses import dataclass, field


class Type:
    pass


# --------------------------------------------------------------------------- C


@dataclass(frozen=True)
class CInt(Type):
    bits: int
    signed: bool
    boolean: bool = field(default=False, compare=False)   # _Bool: conversion yields 0 or 1
    model: str = field(default="", compare=False)         # "long": width depends on the data model
                                                          # (long, size_t, ptrdiff_t: 64 on LP64, 32 on ILP32)

    def __str__(self):
        if self.boolean:
            return "bool"
        names = {(8, True): "char", (8, False): "unsigned char", (16, True): "short",
                 (16, False): "unsigned short", (32, True): "int", (32, False): "unsigned",
                 (64, True): "long", (64, False): "size_t"}
        return names[(self.bits, self.signed)]


@dataclass(frozen=True)
class CVoid(Type):
    def __str__(self):
        return "void"


@dataclass(frozen=True)
class CPtr(Type):
    elem: Type
    const: bool = False

    def __str__(self):
        return f"{'const ' if self.const else ''}{self.elem}*"


@dataclass(frozen=True)
class CFunPtr(Type):
    ret: Type
    params: tuple

    def __str__(self):
        return f"{self.ret}(*)({', '.join(map(str, self.params))})"


@dataclass(frozen=True)
class CStruct(Type):
    """A C struct; `fields` = ((name, Type), ...) in declaration order."""
    name: str
    fields: tuple
    typedef: str | None = None   # spelling for anonymous `typedef struct {...} T`

    def __str__(self):
        return self.typedef or f"struct {self.name}"

    def field(self, f: str) -> Type:
        for n, t in self.fields:
            if n == f:
                return t
        raise KeyError(f"{self} has no field {f}")


class CRecStruct(CStruct):
    """A struct whose fields may point back to it (`struct node { struct node *next; }`), built by
    `cfront.parse_c(..., lenient=True)`: created with no fields when its tag is registered, completed
    once (`_complete`) after its fields are typed, so `t.field("next") == CPtr(t)` is the same object.
    Equality and hashing are nominal (tag and typedef name), so they terminate on cycles."""

    def __init__(self, name: str, fields: tuple = (), typedef: str | None = None):
        super().__init__(name, fields, typedef)
        object.__setattr__(self, "complete", False)

    def _complete(self, fields: tuple):
        object.__setattr__(self, "fields", tuple(fields))
        object.__setattr__(self, "complete", True)

    def __eq__(self, other):
        return isinstance(other, CRecStruct) and (self.name, self.typedef) == (other.name, other.typedef)

    def __hash__(self):
        return hash(("CRecStruct", self.name, self.typedef))

    def __repr__(self):
        names = ", ".join(n or "?" for n, _ in self.fields)
        return f"CRecStruct({self.name!r}, fields=[{names}], typedef={self.typedef!r})"


def leaf_paths(t: Type, prefix: tuple = ()) -> list:
    """[(path, leaf type)] of a (possibly nested) struct type; [((), t)] for non-structs."""
    if isinstance(t, (CStruct, RStruct)):
        out = []
        for n, ft in t.fields:
            out += leaf_paths(ft, prefix + (n,))
        return out
    return [(prefix, t)]


C_INT = CInt(32, True)
C_UINT = CInt(32, False)
C_LONG = CInt(64, True)
C_SIZE = CInt(64, False)
C_CHAR = CInt(8, True)
C_UCHAR = CInt(8, False)
C_VOIDPTR = CPtr(CVoid())


# ------------------------------------------------------------------------ Rust


@dataclass(frozen=True)
class RInt(Type):
    bits: int
    signed: bool

    def __str__(self):
        if self.bits == 64 and not self.signed:
            return "usize"
        return f"{'i' if self.signed else 'u'}{self.bits}"


@dataclass(frozen=True)
class RBool(Type):
    def __str__(self):
        return "bool"


@dataclass(frozen=True)
class RUnit(Type):
    def __str__(self):
        return "()"


@dataclass(frozen=True)
class RSlice(Type):
    """`&[T]` (mut=False) or `&mut [T]` (mut=True)."""
    elem: Type
    mut: bool = False

    def __str__(self):
        return f"&{'mut ' if self.mut else ''}[{self.elem}]"


@dataclass(frozen=True)
class RVec(Type):
    elem: Type

    def __str__(self):
        return f"Vec<{self.elem}>"


@dataclass(frozen=True)
class RSet(Type):
    """`HashSet<T>` / `BTreeSet<T>`: a finite set (both compare as sets)."""
    elem: Type
    kind: str = "HashSet"

    def __str__(self):
        return f"{self.kind}<{self.elem}>"

    def __eq__(self, other):
        return isinstance(other, RSet) and self.elem == other.elem

    def __hash__(self):
        return hash(("RSet", self.elem))


@dataclass(frozen=True)
class RFloat(Type):
    """`f32` / `f64` (IEEE 754 binary32 / binary64). `bits=None`: an unsuffixed float literal
    (`1.5`), which takes the float type of the other operand, like an untyped integer literal."""
    bits: int | None = 64

    def __str__(self):
        return f"f{self.bits}" if self.bits else "{float}"


@dataclass(frozen=True)
class RChar(Type):
    """Rust `char`: a Unicode scalar value (0..=0x10FFFF without the surrogates 0xD800..=0xDFFF)."""

    def __str__(self):
        return "char"


@dataclass(frozen=True)
class RStr(Type):
    """`&str` (owned=False) / `String` (owned=True): a UTF-8 byte sequence. Both have the same
    values in the extensional model (compatible with each other)."""
    owned: bool = False

    def __str__(self):
        return "String" if self.owned else "&str"


@dataclass(frozen=True)
class RFieldlessEnum(Type):
    """A fieldless Rust enum declared in the contract's `types`: `enum Color { Red = 0, Green = 1 }`.
    `variants` = ((name, discriminant), ...); a value is represented by its discriminant."""
    name: str
    variants: tuple
    repr: str | None = None       # `#[repr(i8)]` etc., informational

    def __str__(self):
        return self.name

    def disc(self, variant: str) -> int:
        for n, d in self.variants:
            if n == variant:
                return d
        raise KeyError(f"{self.name} has no variant {variant}")

    def discs(self) -> tuple:
        return tuple(d for _, d in self.variants)


@dataclass(frozen=True)
class RBox(Type):
    """`Box<T>`: an owned heap value, value-equivalent to `T` (used as `Option<Box<T>>` for
    nullable pointers to structs)."""
    inner: Type

    def __str__(self):
        return f"Box<{self.inner}>"


@dataclass(frozen=True)
class RRef(Type):
    inner: Type
    mut: bool = False

    def __str__(self):
        return f"&{'mut ' if self.mut else ''}{self.inner}"


@dataclass(frozen=True)
class ROption(Type):
    inner: Type

    def __str__(self):
        return f"Option<{self.inner}>"


@dataclass(frozen=True)
class RResult(Type):
    ok: Type
    err: Type

    def __str__(self):
        return f"Result<{self.ok}, {self.err}>"


@dataclass(frozen=True)
class RTuple(Type):
    items: tuple

    def __str__(self):
        return f"({', '.join(map(str, self.items))})"


@dataclass(frozen=True)
class RClosure(Type):
    params: tuple
    ret: Type

    def __str__(self):
        return f"impl FnMut({', '.join(map(str, self.params))}) -> {self.ret}"


@dataclass(frozen=True)
class RRange(Type):
    elem: Type

    def __str__(self):
        return f"Range<{self.elem}>"


@dataclass(frozen=True)
class RStruct(Type):
    """A Rust struct with named fields; `fields` = ((name, Type), ...)."""
    name: str
    fields: tuple

    def __str__(self):
        return self.name

    def field(self, f: str) -> Type:
        for n, t in self.fields:
            if n == f:
                return t
        raise KeyError(f"{self} has no field {f}")


@dataclass(frozen=True)
class TAny(Type):
    """Wildcard used for the unconstrained side of `Some`/`Ok`/`Err`/`None`."""

    def __str__(self):
        return "_"


R_I32 = RInt(32, True)
R_I64 = RInt(64, True)
R_U32 = RInt(32, False)
R_U8 = RInt(8, False)
R_USIZE = RInt(64, False)


def is_int(t: Type) -> bool:
    return isinstance(t, (CInt, RInt))


def rust_of(t: Type) -> Type:
    """The Rust type that a C scalar type maps to under identity representation."""
    if isinstance(t, CInt):
        return RInt(t.bits, t.signed)
    if type(t).__name__ == "CFloat":          # C float / double (class added with the CBMC decls)
        return RFloat(getattr(t, "bits", 64))
    return t


def strip_ref(t: Type) -> Type:
    """`&T` for scalar `T` is value-equivalent to `T` in the extensional model."""
    while (isinstance(t, RRef) and not isinstance(t.inner, RVec)) or isinstance(t, RBox):
        t = t.inner                                      # Box<T> is value-equivalent to T as well
    return t


def compatible(have: Type, want: Type) -> bool:
    """Whether a value of DSL type `have` can be passed where Rust type `want` is expected."""
    have, want = strip_ref(have), strip_ref(want)
    if isinstance(have, TAny) or isinstance(want, TAny):
        return True
    if is_int(have) and is_int(want):
        return have.bits == want.bits and have.signed == want.signed
    if isinstance(have, RFloat) and isinstance(want, RFloat):
        return have.bits is None or want.bits is None or have.bits == want.bits
    if isinstance(have, RStr) and isinstance(want, RStr):
        return True                                      # &str and String hold the same values
    if isinstance(have, RSlice) and isinstance(want, RSlice):
        return have.mut == want.mut and compatible(have.elem, want.elem)
    if isinstance(have, RVec):
        if isinstance(want, RRef) and isinstance(want.inner, RVec):
            return compatible(have.elem, want.inner.elem)
        if isinstance(want, RVec):
            return compatible(have.elem, want.elem)
        return False
    if isinstance(have, ROption) and isinstance(want, ROption):
        return compatible(have.inner, want.inner)
    if isinstance(have, RResult) and isinstance(want, RResult):
        return compatible(have.ok, want.ok) and compatible(have.err, want.err)
    if isinstance(have, RTuple) and isinstance(want, RTuple):
        return len(have.items) == len(want.items) and all(
            compatible(a, b) for a, b in zip(have.items, want.items))
    if isinstance(have, RClosure) and isinstance(want, RClosure):
        return len(have.params) == len(want.params) and all(
            compatible(a, b) for a, b in zip(have.params, want.params)) and compatible(have.ret, want.ret)
    if isinstance(have, RSet) and isinstance(want, RSet):
        return compatible(have.elem, want.elem)
    if isinstance(have, RRange) and isinstance(want, RRange):
        return compatible(have.elem, want.elem)
    if isinstance(have, RStruct) and isinstance(want, RStruct):
        return have.name == want.name and len(have.fields) == len(want.fields) and all(
            a == b and compatible(x, y) for (a, x), (b, y) in zip(have.fields, want.fields))
    return have == want


def unify(a: Type, b: Type) -> Type | None:
    """Least informative common type of two branch types (for `If`)."""
    if isinstance(a, TAny):
        return b
    if isinstance(b, TAny):
        return a
    if isinstance(a, ROption) and isinstance(b, ROption):
        inner = unify(a.inner, b.inner)
        return None if inner is None else ROption(inner)
    if isinstance(a, RResult) and isinstance(b, RResult):
        ok, err = unify(a.ok, b.ok), unify(a.err, b.err)
        return None if ok is None or err is None else RResult(ok, err)
    if isinstance(a, RTuple) and isinstance(b, RTuple) and len(a.items) == len(b.items):
        items = [unify(x, y) for x, y in zip(a.items, b.items)]
        return None if any(i is None for i in items) else RTuple(tuple(items))
    if isinstance(a, RVec) and isinstance(b, RVec):     # EmptyVec (Vec<_>) takes the other branch's type
        elem = unify(a.elem, b.elem)
        return None if elem is None else RVec(elem)
    if isinstance(a, RFloat) and isinstance(b, RFloat) and a.bits is None:
        return b if compatible(a, b) else None
    if compatible(a, b):
        return a
    return None


# ------------------------------------------------- C (declarations of real code)
# Used by `semadapt.cbmc.decls`, which extracts the declarations of arbitrary C projects for the
# CBMC back end. Every type prints as a valid C type name (`str(t)`); `c_decl(t, name)` prints a
# declaration with a declarator (arrays, pointers to arrays, function pointers).


@dataclass(frozen=True)
class CFloat(Type):
    """`float` (32), `double` (64), `long double` (80), `_Float128` (128)."""
    bits: int

    def __str__(self):
        return {32: "float", 64: "double", 80: "long double", 128: "_Float128"}[self.bits]


@dataclass(frozen=True)
class CUnion(Type):
    """A C union; `fields` = ((name, Type), ...). Anonymous unions print inline."""
    name: str
    fields: tuple
    typedef: str | None = None

    def __str__(self):
        if self.typedef:
            return self.typedef
        if self.name.startswith("__anon"):
            return "union { " + " ".join(c_decl(t, n or "") + ";" for n, t in self.fields) + " }"
        return f"union {self.name}"

    def field(self, f: str) -> Type:
        for n, t in self.fields:
            if n == f:
                return t
        raise KeyError(f"{self} has no field {f}")


@dataclass(frozen=True)
class CEnum(Type):
    """A C enum; `values` = ((constant, int), ...) in declaration order."""
    name: str
    values: tuple
    typedef: str | None = None

    def __str__(self):
        if self.typedef:
            return self.typedef
        if self.name.startswith("__anon"):
            return str(self.int_type)       # an anonymous enum is only nameable as its integer type
        return f"enum {self.name}"

    @property
    def int_type(self) -> CInt:
        """The integer type gcc gives the enum (unsigned int if no value is negative)."""
        vs = [v for _, v in self.values] or [0]
        if min(vs) >= 0:
            return CInt(32, False) if max(vs) <= 0xFFFFFFFF else CInt(64, False)
        return CInt(32, True) if -2**31 <= min(vs) and max(vs) < 2**31 else CInt(64, True)


@dataclass(frozen=True)
class CArray(Type):
    """`elem[n]`; `n` is None for `elem[]` (flexible array member, unsized parameter/extern)."""
    elem: Type
    n: int | None

    def __str__(self):
        return c_decl(self, "")


@dataclass(frozen=True)
class COpaque(Type):
    """A type the extractor could not (or chose not to) model, e.g. `__m128i`, `va_list`; `text` is
    its C spelling."""
    text: str

    def __str__(self):
        return self.text


def c_decl(t: Type, name: str = "") -> str:
    """C declaration of `name` with type `t` (`name=""`: an abstract type name), e.g.
    `c_decl(CArray(C_INT, 4), "a") == "int a[4]"`, `c_decl(CPtr(CArray(C_INT, 4)), "p") ==
    "int (*p)[4]"`, `c_decl(CFunPtr(C_INT, (C_INT,)), "f") == "int (*f)(int)"`."""

    def go(t: Type, d: str, const: bool) -> str:
        if isinstance(t, CPtr):
            d = "*" + ("const " if const else "") + d
            if isinstance(t.elem, CArray):
                d = "(" + d + ")"
            return go(t.elem, d, t.const)
        if isinstance(t, CArray):
            return go(t.elem, f"{d}[{'' if t.n is None else t.n}]", const)
        if isinstance(t, CFunPtr):
            ps = ", ".join(c_decl(p, "") for p in t.params) or "void"
            return go(t.ret, f"(*{'const ' if const else ''}{d})({ps})", False)
        if isinstance(t, CStruct) and t.typedef is None and t.name.startswith("__anon"):
            base = "struct { " + " ".join(c_decl(ft, fn or "") + ";" for fn, ft in t.fields) + " }"
        else:
            base = str(t)
        base = ("const " if const else "") + base
        return f"{base} {d}" if d else base

    return go(t, name, False).strip()

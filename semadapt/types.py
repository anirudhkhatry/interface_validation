"""Type language shared by the C side, the Rust side, and the adapter DSL.

C types describe source-function parameters; Rust types describe target
parameters and the abstract values that adapter terms construct.
"""
from __future__ import annotations

from dataclasses import dataclass


class Type:
    pass


# --------------------------------------------------------------------------- C


@dataclass(frozen=True)
class CInt(Type):
    bits: int
    signed: bool

    def __str__(self):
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
    return t


def strip_ref(t: Type) -> Type:
    """`&T` for scalar `T` is value-equivalent to `T` in the extensional model."""
    while isinstance(t, RRef) and not isinstance(t.inner, RVec):
        t = t.inner
    return t


def compatible(have: Type, want: Type) -> bool:
    """Whether a value of DSL type `have` can be passed where Rust type `want` is expected."""
    have, want = strip_ref(have), strip_ref(want)
    if isinstance(have, TAny) or isinstance(want, TAny):
        return True
    if is_int(have) and is_int(want):
        return have.bits == want.bits and have.signed == want.signed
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
    if compatible(a, b):
        return a
    return None

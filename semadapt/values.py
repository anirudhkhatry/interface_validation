"""Symbolic value domain shared by the C interpreter, the Rust interpreter and the adapter.

Memory is modelled extensionally (plan section 10): a C pointer is (region, offset,
null-flag), and a region is a z3 array plus a symbolic allocated size. Rust sequences
are logical views (array, base offset, length) — no concrete addresses anywhere.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

import z3

from .types import (RBool, RClosure, RInt, ROption, RRange, RRef, RResult, RSlice, RStruct,
                    RTuple, RUnit, RVec, Type, strip_ref)

BV64 = z3.BitVecSort(64)


def bv(v: int, bits: int):
    return z3.BitVecVal(v, bits)


def u64(v: int):
    return z3.BitVecVal(v, 64)


@dataclass
class IntV:
    term: Any
    bits: int
    signed: bool

    def __repr__(self):
        return f"IntV({self.term}:{'i' if self.signed else 'u'}{self.bits})"


@dataclass
class BoolV:
    term: Any


@dataclass
class UnitV:
    pass


@dataclass
class PtrV:
    region: str | None   # None: the NULL pointer constant
    off: Any             # BV64, in elements
    null: Any            # z3 Bool
    elem: Type
    const: bool = False


@dataclass
class OpaqueV:
    """`void *` context values: an uninterpreted 64-bit token."""
    term: Any


@dataclass
class FunV:
    """A C function pointer: an uninterpreted z3 function (restricted callback model)."""
    decl: Any
    name: str


@dataclass
class SeqV:
    """A logical sequence view: Rust `&[T]`, `&mut [T]` contents, or `Vec<T>` (kind='vec')."""
    arr: Any
    off: Any
    len: Any
    elem_bits: int
    elem_signed: bool
    kind: str = "slice"
    cap: Any = None

    def at(self, i):
        return z3.Select(self.arr, self.off + i)

    def elem(self, i) -> IntV:
        return IntV(self.at(i), self.elem_bits, self.elem_signed)


@dataclass
class OptV:
    some: Any
    val: Any = None


@dataclass
class ResV:
    ok: Any
    okv: Any = None
    errv: Any = None


@dataclass
class TupleV:
    items: list


@dataclass
class StructV:
    """A C or Rust struct value: field name -> value (fields may be nested StructV)."""
    name: str
    fields: dict


@dataclass
class RangeV:
    lo: IntV
    hi: IntV


@dataclass
class ClosureV:
    fn: Callable          # fn(interp_ctx, [values]) -> value
    desc: str
    uf: Any = None        # for adapter-built closures: (FuncDecl, ctx_token)
    ret_bits: int = 32
    ret_signed: bool = True


# --------------------------------------------------------------- operations

def get_path(v, path: tuple):
    """Field `path` of a (nested) struct value."""
    for f in path:
        v = v.fields[f]
    return v


def set_path(v, path: tuple, new):
    """Copy of struct value `v` with field `path` replaced by `new`."""
    if not path:
        return new
    fields = dict(v.fields)
    fields[path[0]] = set_path(fields[path[0]], path[1:], new)
    return StructV(v.name, fields)


def as_bool(v) -> Any:
    if isinstance(v, BoolV):
        return v.term
    if isinstance(v, IntV):
        return v.term != 0
    raise TypeError(f"not a boolean: {v}")


def convert_int(v: IntV, bits: int, signed: bool) -> IntV:
    t = v.term
    if bits > v.bits:
        t = z3.SignExt(bits - v.bits, t) if v.signed else z3.ZeroExt(bits - v.bits, t)
    elif bits < v.bits:
        t = z3.Extract(bits - 1, 0, t)
    return IntV(t, bits, signed)


def val_eq(a, b, N: int):
    """Semantic equality of two abstract values (logical contents for sequences)."""
    if isinstance(a, UnitV) and isinstance(b, UnitV):
        return z3.BoolVal(True)
    if isinstance(a, IntV) and isinstance(b, IntV):
        if a.bits != b.bits:
            b = convert_int(b, a.bits, a.signed)
        return a.term == b.term
    if isinstance(a, BoolV) or isinstance(b, BoolV):
        return as_bool(a) == as_bool(b)
    if isinstance(a, SeqV) and isinstance(b, SeqV):
        cs = [a.len == b.len]
        for i in range(N):
            iv = u64(i)
            cs.append(z3.Implies(z3.ULT(iv, a.len), a.at(iv) == b.at(iv)))
        return z3.And(cs)
    if isinstance(a, OptV) and isinstance(b, OptV):
        both = z3.And(a.some, b.some)
        if a.val is None or b.val is None:
            return z3.And(a.some == b.some, z3.Not(both))
        return z3.And(a.some == b.some, z3.Implies(both, val_eq(a.val, b.val, N)))
    if isinstance(a, ResV) and isinstance(b, ResV):
        cs = [a.ok == b.ok]
        if a.okv is not None and b.okv is not None:
            cs.append(z3.Implies(z3.And(a.ok, b.ok), val_eq(a.okv, b.okv, N)))
        elif a.okv is not None or b.okv is not None:
            cs.append(z3.Not(z3.And(a.ok, b.ok)))
        if a.errv is not None and b.errv is not None:
            cs.append(z3.Implies(z3.And(z3.Not(a.ok), z3.Not(b.ok)), val_eq(a.errv, b.errv, N)))
        elif a.errv is not None or b.errv is not None:
            cs.append(z3.Or(a.ok, b.ok))
        return z3.And(cs)
    if isinstance(a, TupleV) and isinstance(b, TupleV):
        if len(a.items) != len(b.items):
            return z3.BoolVal(False)
        return z3.And([val_eq(x, y, N) for x, y in zip(a.items, b.items)] or [z3.BoolVal(True)])
    if isinstance(a, RangeV) and isinstance(b, RangeV):
        return z3.And(val_eq(a.lo, b.lo, N), val_eq(a.hi, b.hi, N))
    if isinstance(a, StructV) and isinstance(b, StructV):
        if set(a.fields) != set(b.fields):
            return z3.BoolVal(False)
        return z3.And([val_eq(a.fields[k], b.fields[k], N) for k in a.fields] or [z3.BoolVal(True)])
    raise TypeError(f"cannot compare {type(a).__name__} with {type(b).__name__}")


def ite_val(c, a, b):
    """Symbolic if-then-else over abstract values of the same shape."""
    if a is None:
        return b
    if b is None:
        return a
    if isinstance(a, IntV) and isinstance(b, IntV):
        if a.bits != b.bits:
            b = convert_int(b, a.bits, a.signed)
        return IntV(z3.If(c, a.term, b.term), a.bits, a.signed)
    if isinstance(a, BoolV) and isinstance(b, BoolV):
        return BoolV(z3.If(c, a.term, b.term))
    if isinstance(a, UnitV) and isinstance(b, UnitV):
        return a
    if isinstance(a, SeqV) and isinstance(b, SeqV):
        cap = None if a.cap is None or b.cap is None else z3.If(c, a.cap, b.cap)
        return SeqV(z3.If(c, a.arr, b.arr), z3.If(c, a.off, b.off), z3.If(c, a.len, b.len),
                    a.elem_bits, a.elem_signed, a.kind, cap)
    if isinstance(a, OptV) and isinstance(b, OptV):
        return OptV(z3.If(c, a.some, b.some), ite_val(c, a.val, b.val))
    if isinstance(a, ResV) and isinstance(b, ResV):
        return ResV(z3.If(c, a.ok, b.ok), ite_val(c, a.okv, b.okv), ite_val(c, a.errv, b.errv))
    if isinstance(a, TupleV) and isinstance(b, TupleV):
        return TupleV([ite_val(c, x, y) for x, y in zip(a.items, b.items)])
    if isinstance(a, StructV) and isinstance(b, StructV) and set(a.fields) == set(b.fields):
        return StructV(a.name, {k: ite_val(c, a.fields[k], b.fields[k]) for k in a.fields})
    raise TypeError(f"cannot merge {type(a).__name__} with {type(b).__name__}")


# ----------------------------------------------------------- concretization

def _int_of(term, model, bits, signed) -> int:
    v = model.eval(term, model_completion=True)
    n = v.as_long()
    if signed and n >= 1 << (bits - 1):
        n -= 1 << bits
    return n


def concretize(v, model, N: int = 64):
    """Turn an abstract value into plain Python data under a z3 model."""
    if isinstance(v, IntV):
        return _int_of(v.term, model, v.bits, v.signed)
    if isinstance(v, BoolV):
        return z3.is_true(model.eval(v.term, model_completion=True))
    if isinstance(v, UnitV):
        return ()
    if isinstance(v, SeqV):
        n = model.eval(v.len, model_completion=True).as_long()
        items = [_int_of(v.at(u64(i)), model, v.elem_bits, v.elem_signed) for i in range(min(n, N))]
        if v.kind == "vec":
            cap = None if v.cap is None else model.eval(v.cap, model_completion=True).as_long()
            return {"vec": items, "cap": cap}
        return items
    if isinstance(v, OptV):
        if z3.is_true(model.eval(v.some, model_completion=True)):
            return ("Some", concretize(v.val, model, N))
        return ("None",)
    if isinstance(v, ResV):
        if z3.is_true(model.eval(v.ok, model_completion=True)):
            return ("Ok", concretize(v.okv, model, N))
        return ("Err", concretize(v.errv, model, N))
    if isinstance(v, TupleV):
        return tuple(concretize(x, model, N) for x in v.items)
    if isinstance(v, StructV):
        return {"__struct__": v.name, **{k: concretize(x, model, N) for k, x in v.fields.items()}}
    if isinstance(v, RangeV):
        return ("Range", concretize(v.lo, model, N), concretize(v.hi, model, N))
    if isinstance(v, ClosureV):
        return ("Closure", v.desc)
    if isinstance(v, PtrV):
        return ("Ptr", v.region, model.eval(v.off, model_completion=True).as_long())
    if isinstance(v, OpaqueV):
        return ("Opaque", model.eval(v.term, model_completion=True).as_long())
    raise TypeError(f"cannot concretize {v!r}")


def zero_of(t: Type):
    """A placeholder value of Rust type `t` (used e.g. as payload of `None`)."""
    t = strip_ref(t)
    if isinstance(t, RInt):
        return IntV(bv(0, t.bits), t.bits, t.signed)
    if isinstance(t, RBool):
        return BoolV(z3.BoolVal(False))
    if isinstance(t, RUnit):
        return UnitV()
    if isinstance(t, ROption):
        return OptV(z3.BoolVal(False), None)
    if isinstance(t, RTuple):
        return TupleV([zero_of(x) for x in t.items])
    if isinstance(t, RStruct):
        return StructV(t.name, {n: zero_of(ft) for n, ft in t.fields})
    return None

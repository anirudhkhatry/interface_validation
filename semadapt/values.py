"""Symbolic value domain shared by the C interpreter, the Rust interpreter and the adapter.

Memory is modelled extensionally: a C pointer is (region, offset,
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
    """`void *` context values: an uninterpreted 64-bit token. With stateful callbacks the
    token addresses a one-cell region `region` holding the context's abstract state."""
    term: Any
    region: str | None = None


@dataclass
class FunV:
    """A C function pointer: an uninterpreted z3 function (restricted callback model).
    Stateful callbacks (`next` set): a call f(x, ctx) with context state c returns
    decl(x, c) = G(x, c) and moves the state to next(x, c) = H(x, c)."""
    decl: Any
    name: str
    next: Any = None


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
class SetV:
    """The set of a sequence's elements (Rust HashSet / BTreeSet)."""
    seq: SeqV


@dataclass
class MsetV:
    """A sequence's elements in ascending order (Rust `Vec<T>`): compared as a multiset."""
    seq: SeqV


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
    state: Any = None     # stateful callbacks: the context state the closure owns (FnMut) ...
    frozen: bool = False  # ... or, frozen, the state it keeps for every call (x -> G(x, c0))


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


def _same_elems(a: SeqV, b: SeqV):
    """Sequences of different element widths meet only when one is the literal empty sequence
    (`EmptyVec`, element type open): it takes the other's element type."""
    if a.elem_bits == b.elem_bits:
        return a, b

    def empty_like(x, y):
        return SeqV(z3.K(BV64, z3.BitVecVal(0, y.elem_bits)), x.off, x.len, y.elem_bits, y.elem_signed, x.kind, x.cap)
    if z3.is_bv_value(a.len) and a.len.as_long() == 0:
        return empty_like(a, b), b
    if z3.is_bv_value(b.len) and b.len.as_long() == 0:
        return a, empty_like(b, a)
    return a, b


def val_eq(a, b, N: int | None, same_run: bool = False):
    """Semantic equality of two abstract values (logical contents for sequences).

    N bounds the sequence comparison to the first N elements (bounded checking); N=None
    compares every element (`len` equal and ∀k < len), for unbounded proofs.
    C pointers (e.g. inside a struct) compare only within one run (`same_run`: Frame(*p)), as
    (block, offset) or both NULL; across two runs block names mean nothing (TypeError)."""
    if same_run and isinstance(a, PtrV) and isinstance(b, PtrV):
        na = z3.BoolVal(True) if a.region is None else a.null
        nb = z3.BoolVal(True) if b.region is None else b.null
        same = z3.BoolVal(a.region == b.region and a.region is not None)
        return z3.Or(z3.And(na, nb), z3.And(z3.Not(na), z3.Not(nb), same, a.off == b.off if z3.is_true(same) else same))
    if same_run and isinstance(a, StructV) and isinstance(b, StructV) and set(a.fields) == set(b.fields):
        return z3.And([val_eq(a.fields[k], b.fields[k], N, True) for k in a.fields] or [z3.BoolVal(True)])
    if isinstance(a, UnitV) and isinstance(b, UnitV):
        return z3.BoolVal(True)
    if type(a).__name__ == "LitV" or type(b).__name__ == "LitV":      # untyped integer literals
        if type(a).__name__ == "LitV" and type(b).__name__ == "LitV":
            return z3.BoolVal(a.value == b.value)
        lit, other = (a, b) if type(a).__name__ == "LitV" else (b, a)
        if isinstance(other, IntV):
            return other.term == z3.BitVecVal(lit.value, other.bits)
    if isinstance(a, IntV) and isinstance(b, IntV):
        if a.bits != b.bits:
            b = convert_int(b, a.bits, a.signed)
        return a.term == b.term
    if isinstance(a, BoolV) or isinstance(b, BoolV):
        return as_bool(a) == as_bool(b)
    if isinstance(a, SeqV) and isinstance(b, SeqV):
        a, b = _same_elems(a, b)
        cs = [a.len == b.len]
        if N is None:
            k = z3.BitVec("seq!k", 64)
            return z3.And(a.len == b.len, z3.ForAll([k], z3.Implies(z3.ULT(k, a.len), a.at(k) == b.at(k))))
        for i in range(N):
            iv = u64(i)
            cs.append(z3.Implies(z3.ULT(iv, a.len), a.at(iv) == b.at(iv)))
        return z3.And(cs)
    if isinstance(a, SetV) and isinstance(b, SetV):
        return z3.And(_subset(a.seq, b.seq, N), _subset(b.seq, a.seq, N))
    if isinstance(a, MsetV) and isinstance(b, MsetV):
        return _same_counts(a.seq, b.seq, N)
    if isinstance(a, SeqV) and isinstance(b, MsetV):
        a, b = b, a
    if isinstance(a, MsetV) and isinstance(b, SeqV):     # a plain Vec equals Sorted(s): sorted, same multiset
        return z3.And(_same_counts(a.seq, b, N), _ascending(b, N))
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
    if isinstance(a, ClosureV) and isinstance(b, ClosureV) and a.state is not None and b.state is not None \
            and a.frozen == b.frozen and a.uf[0] == b.uf[0]:
        if not a.frozen:              # FnMut closures over the same callback: equal owned states
            return a.state == b.state
        decl = a.uf[0]                # Fn closures x -> G(x, c0): equal as functions
        xs = [z3.FreshConst(decl.domain(i), "clo!x") for i in range(decl.arity() - 1)]
        return z3.ForAll(xs, decl(*xs, a.state) == decl(*xs, b.state))
    if isinstance(a, StructV) and isinstance(b, StructV):
        if set(a.fields) != set(b.fields):
            return z3.BoolVal(False)
        return z3.And([val_eq(a.fields[k], b.fields[k], N) for k in a.fields] or [z3.BoolVal(True)])
    raise TypeError(f"cannot compare {type(a).__name__} with {type(b).__name__}")


def _subset(x: SeqV, y: SeqV, N):
    """Every element of x occurs in y."""
    if N is None:
        i, j = z3.BitVec("set!i", 64), z3.BitVec("set!j", 64)
        return z3.ForAll([i], z3.Implies(z3.ULT(i, x.len),
                                         z3.Exists([j], z3.And(z3.ULT(j, y.len), y.at(j) == x.at(i)))))
    return z3.And([z3.Implies(z3.ULT(u64(i), x.len),
                              z3.Or([z3.And(z3.ULT(u64(j), y.len), y.at(u64(j)) == x.at(u64(i))) for j in range(N)]))
                   for i in range(N)])


def _same_counts(x: SeqV, y: SeqV, N):
    """x and y are permutations of each other: equal lengths, every element equally often."""
    from . import spec
    def counts_agree(s, i):
        v = s.at(i)
        return spec.seq_count(x, v, N) == spec.seq_count(y, v, N)
    if N is None:
        i = z3.BitVec("mset!i", 64)
        return z3.And(x.len == y.len, z3.ForAll([i], z3.Implies(z3.ULT(i, x.len), counts_agree(x, i))))
    return z3.And([x.len == y.len] + [z3.Implies(z3.ULT(u64(i), x.len), counts_agree(x, u64(i))) for i in range(N)])


def _ascending(s: SeqV, N):
    le = (lambda a, b: a <= b) if s.elem_signed else z3.ULE
    if N is None:
        i = z3.BitVec("mset!j", 64)
        return z3.ForAll([i], z3.Implies(z3.ULT(i + 1, s.len), le(s.at(i), s.at(i + 1))))
    return z3.And([z3.Implies(z3.ULT(u64(i + 1), s.len), le(s.at(u64(i)), s.at(u64(i + 1)))) for i in range(N)]
                  or [z3.BoolVal(True)])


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
        a, b = _same_elems(a, b)
        cap = None if a.cap is None or b.cap is None else z3.If(c, a.cap, b.cap)
        return SeqV(z3.If(c, a.arr, b.arr), z3.If(c, a.off, b.off), z3.If(c, a.len, b.len),
                    a.elem_bits, a.elem_signed, a.kind, cap)
    if isinstance(a, SetV) and isinstance(b, SetV):
        return SetV(ite_val(c, a.seq, b.seq))
    if isinstance(a, MsetV) and isinstance(b, MsetV):
        return MsetV(ite_val(c, a.seq, b.seq))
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
    if isinstance(v, SetV):
        return {"set": sorted(set(concretize(v.seq, model, N)))}
    if isinstance(v, MsetV):
        return sorted(concretize(v.seq, model, N))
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

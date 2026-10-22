"""Denotation of adapter terms over C states.

`TermEval` evaluates E-terms in the C pre-state (alpha), O-terms over a complete C
transition (gamma: pre-state, return value, post-state), and P-terms (domain and
obligations). Every memory read records a *validity side condition* — the adapter
itself must not read outside a valid region — guarded by the conditions under which
the read happens (e.g. the payload of `OptionIf(p != NULL, *p)` is only read when
`p != NULL`).
"""
from __future__ import annotations

import z3

from . import dsl
from .cfront import CInputs, field_region, region_size
from .rustfront import LitV
from .types import CInt, CStruct, RInt, TAny, Type
from .values import (StructV, BoolV, ClosureV, FunV, IntV, OpaqueV, OptV, PtrV, RangeV, ResV, SeqV,
                     TupleV, UnitV, convert_int, ite_val, u64, val_eq)


class EvalError(Exception):
    pass


def _int_type(t: Type):
    if isinstance(t, (CInt, RInt)):
        return t.bits, t.signed
    return None


class TermEval:
    def __init__(self, inputs: CInputs, N: int, pre_mem=None, post_mem=None, ret=None):
        self.inputs = inputs
        self.args = inputs.args
        self.regions = inputs.regions
        self.N = N
        self.mem = {"pre": pre_mem if pre_mem is not None else inputs.mem, "post": post_mem}
        self.ret = ret
        self.side: list = []      # [(z3 Bool, message)]
        self._guards: list = []

    # ------------------------------------------------------------ helpers
    def _require(self, cond, msg):
        g = z3.And(self._guards) if self._guards else z3.BoolVal(True)
        self.side.append((z3.Implies(g, cond), msg))

    def side_condition(self):
        return z3.And([c for c, _ in self.side]) if self.side else z3.BoolVal(True)

    def _guarded(self, cond, fn):
        self._guards.append(cond)
        try:
            return fn()
        finally:
            self._guards.pop()

    def _memory(self, state):
        if state is None:
            raise EvalError("memory read outside Pre/Post")
        mem = self.mem[state]
        if mem is None:
            raise EvalError(f"no {state}-state available")
        return mem

    def valid(self, p: PtrV, n):
        if p.region is None:
            return z3.BoolVal(False)
        size = region_size(self.regions, p.region)
        return z3.And(z3.Not(p.null), z3.ULE(p.off, size), z3.ULE(n, size - p.off))

    def _read_struct(self, mem, p: PtrV, t: CStruct, path: tuple):
        fields = {}
        for n, ft in t.fields:
            if isinstance(ft, CStruct):
                fields[n] = self._read_struct(mem, p, ft, path + (n,))
            else:
                fields[n] = IntV(z3.Select(mem[field_region(p.region, path + (n,))], p.off), ft.bits, ft.signed)
        return StructV(t.name, fields)

    def as_u64(self, v) -> object:
        if isinstance(v, LitV):
            return u64(v.value)
        if isinstance(v, IntV):
            return convert_int(v, 64, v.signed).term
        raise EvalError(f"expected integer, got {v}")

    def _pair(self, a, b):
        if isinstance(a, LitV) and isinstance(b, LitV):
            a = IntV(z3.BitVecVal(a.value, 64), 64, True)
        if isinstance(a, LitV):
            a = IntV(z3.BitVecVal(a.value, b.bits), b.bits, b.signed)
        if isinstance(b, LitV):
            b = IntV(z3.BitVecVal(b.value, a.bits), a.bits, a.signed)
        return a, b

    # ---------------------------------------------------------- E/O-terms
    def ev(self, t: dsl.Term, state):
        if isinstance(t, dsl.Pred):
            return BoolV(self.pred(t, state))
        if isinstance(t, dsl.Var):
            return self.args[t.name]
        if isinstance(t, dsl.Const):
            it = _int_type(t.ty)
            if it is None:
                return LitV(t.value)
            return IntV(z3.BitVecVal(t.value, it[0]), it[0], it[1])
        if isinstance(t, dsl.Cast):
            v = self.ev(t.e, state)
            if isinstance(v, SeqV):   # same-width element reinterpretation (type-checked)
                return SeqV(v.arr, v.off, v.len, v.elem_bits, t.ty.elem.signed, v.kind, v.cap)
            bits, signed = _int_type(t.ty)
            if isinstance(v, LitV):
                return IntV(z3.BitVecVal(v.value, bits), bits, signed)
            return convert_int(v, bits, signed)
        if isinstance(t, dsl.Arith):
            a, b = self._pair(self.ev(t.a, state), self.ev(t.b, state))
            return IntV(a.term + b.term if t.op == "+" else a.term - b.term, a.bits, a.signed)
        if isinstance(t, dsl.Tuple):
            return TupleV([self.ev(i, state) for i in t.items])
        if isinstance(t, dsl.Field):
            v = self.ev(t.e, state)
            if isinstance(t.index, int):
                return v.items[t.index]
            if isinstance(v, PtrV) and isinstance(v.elem, CStruct):  # p.f through a struct pointer
                mem = self._memory(state)
                self._require(self.valid(v, u64(1)), f"{dsl.pretty(t)} must be a valid location")
                v = self._read_struct(mem, v, v.elem, ())
            if not isinstance(v, StructV):
                raise EvalError(f"field access on a non-struct: {dsl.pretty(t)}")
            return v.fields[t.index]
        if isinstance(t, dsl.StructLit):
            return StructV(t.name, {n: self._concrete_int(self.ev(x, state)) for n, x in t.fields})
        if isinstance(t, dsl.Deref):
            p = self.ev(t.e, state)
            mem = self._memory(state)
            self._require(self.valid(p, u64(1)), f"{dsl.pretty(t)} must be a valid location")
            if isinstance(p.elem, CStruct):
                return self._read_struct(mem, p, p.elem, ())
            return IntV(z3.Select(mem[p.region], p.off), p.elem.bits, p.elem.signed)
        if isinstance(t, dsl.Offset):
            p = self.ev(t.p, state)
            return PtrV(p.region, p.off + self.as_u64(self.ev(t.k, state)), p.null, p.elem, p.const)
        if isinstance(t, (dsl.Slice, dsl.SliceMut, dsl.Prefix)):
            p = self.ev(t.p, state)
            n = self.as_u64(self.ev(t.n, state))
            mem = self._memory(state)
            self._require(self.valid(p, n), f"{dsl.pretty(t)} must lie inside a valid region")
            return SeqV(mem[p.region], p.off, n, p.elem.bits, p.elem.signed)
        if isinstance(t, dsl.VecView):
            p = self.ev(t.p, state)
            n = self.as_u64(self.ev(t.len, state))
            mem = self._memory(state)
            cap = None
            self._require(self.valid(p, n), f"{dsl.pretty(t)}: logical contents must be valid")
            if t.cap is not None:
                cap = self.as_u64(self.ev(t.cap, state))
                self._require(z3.And(z3.ULE(n, cap), self.valid(p, cap)),
                              f"{dsl.pretty(t)}: len <= cap and storage for cap elements")
            return SeqV(mem[p.region], p.off, n, p.elem.bits, p.elem.signed, "vec", cap)
        if isinstance(t, dsl.Range):
            lo, hi = self.ev(t.lo, state), self.ev(t.hi, state)
            return RangeV(IntV(self.as_u64(lo), 64, False), IntV(self.as_u64(hi), 64, False))
        if isinstance(t, dsl.OptionIf):
            c = self.pred(t.p, state)
            return OptV(c, self._guarded(c, lambda: self.ev(t.e, state)))
        if isinstance(t, dsl.ResultIf):
            c = self.pred(t.p, state)
            ok = self._guarded(c, lambda: self.ev(t.ok, state))
            err = self._guarded(z3.Not(c), lambda: self.ev(t.err, state))
            return ResV(c, ok, err)
        if isinstance(t, dsl.Closure):
            f, ctx = self.ev(t.f, state), self.ev(t.ctx, state)
            if not isinstance(f, FunV) or not isinstance(ctx, OpaqueV):
                raise EvalError("Closure(f, ctx) needs a function pointer and a void* context")
            return make_closure(f, ctx)
        if isinstance(t, dsl.Return):
            if self.ret is None:
                raise EvalError("Return outside gamma")
            return self.ret
        if isinstance(t, dsl.Pre):
            return self.ev(t.e, "pre")
        if isinstance(t, dsl.Post):
            return self.ev(t.e, "post")
        if isinstance(t, dsl.SomeT):
            return OptV(z3.BoolVal(True), self._concrete_int(self.ev(t.e, state)))
        if isinstance(t, dsl.NoneT):
            return OptV(z3.BoolVal(False), None)
        if isinstance(t, dsl.OkT):
            return ResV(z3.BoolVal(True), self._concrete_int(self.ev(t.e, state)), None)
        if isinstance(t, dsl.ErrT):
            return ResV(z3.BoolVal(False), None, self._concrete_int(self.ev(t.e, state)))
        if isinstance(t, dsl.If):
            c = self.pred(t.p, state)
            a = self._guarded(c, lambda: self.ev(t.a, state))
            b = self._guarded(z3.Not(c), lambda: self.ev(t.b, state))
            return ite_val(c, a, b)
        if isinstance(t, dsl.Unit):
            return UnitV()
        raise EvalError(f"cannot evaluate {t!r}")

    def _concrete_int(self, v):
        if isinstance(v, LitV):
            return IntV(z3.BitVecVal(v.value, 32), 32, True)
        return v

    # ---------------------------------------------------------- P-terms
    def pred(self, p: dsl.Pred, state):
        if isinstance(p, dsl.Cmp):
            a, b = self.ev(p.a, state), self.ev(p.b, state)
            if isinstance(a, (LitV, IntV)) and isinstance(b, (LitV, IntV)):
                a, b = self._pair(a, b)
                x, y = a.term, b.term
                if a.signed or p.op in ("==", "!="):
                    return {"==": x == y, "!=": x != y, "<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[p.op]
                return {"<": z3.ULT(x, y), "<=": z3.ULE(x, y), ">": z3.UGT(x, y), ">=": z3.UGE(x, y)}[p.op]
            r = val_eq(a, b, self.N)
            if p.op == "==":
                return r
            if p.op == "!=":
                return z3.Not(r)
            raise EvalError(f"ordering comparison on non-integers: {dsl.pretty(p)}")
        if isinstance(p, dsl.NonNull):
            v = self.ev(p.e, state)
            return z3.BoolVal(False) if v.region is None else z3.Not(v.null)
        if isinstance(p, dsl.ValidRegion):
            return self.valid(self.ev(p.p, state), self.as_u64(self.ev(p.n, state)))
        if isinstance(p, dsl.ValidCapacity):
            return self.valid(self.ev(p.p, state), self.as_u64(self.ev(p.cap, state)))
        if isinstance(p, dsl.Disjoint):
            (p1, n1), (p2, n2) = p.r1, p.r2
            a, b = self.ev(p1, state), self.ev(p2, state)
            if a.region != b.region:
                return z3.BoolVal(True)  # v1 memory model: distinct parameters never alias
            x, y = self.as_u64(self.ev(n1, state)), self.as_u64(self.ev(n2, state))
            return z3.Or(z3.ULE(a.off + x, b.off), z3.ULE(b.off + y, a.off))
        if isinstance(p, dsl.Frame):
            return val_eq(self.ev(p.e, "pre"), self.ev(p.e, "post"), self.N)
        if isinstance(p, dsl.And):
            return z3.And([self.pred(q, state) for q in p.ps]) if p.ps else z3.BoolVal(True)
        if isinstance(p, dsl.Or):
            return z3.Or([self.pred(q, state) for q in p.ps]) if p.ps else z3.BoolVal(False)
        if isinstance(p, dsl.Not):
            return z3.Not(self.pred(p.p, state))
        if isinstance(p, dsl.Implies):
            a = self.pred(p.a, state)
            return z3.Implies(a, self._guarded(a, lambda: self.pred(p.b, state)))
        if isinstance(p, dsl.TrueP):
            return z3.BoolVal(True)
        raise EvalError(f"cannot evaluate predicate {p!r}")


def make_closure(f: FunV, ctx: OpaqueV) -> ClosureV:
    """Closure(f, ctx) = λx. f(x, ctx) — the higher-order adapter of Example 3."""
    decl = f.decl
    ret_bits = decl.range().size()

    def call(_interp, args):
        conv = []
        for i, a in enumerate(args):
            a = a if not isinstance(a, LitV) else IntV(z3.BitVecVal(a.value, decl.domain(i).size()), decl.domain(i).size(), True)
            conv.append(convert_int(a, decl.domain(i).size(), a.signed).term)
        return IntV(decl(*conv, ctx.term), ret_bits, True)

    return ClosureV(call, f"λx. {f.name}(x, ctx)", uf=(decl, ctx.term), ret_bits=ret_bits)

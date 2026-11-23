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

from . import dsl, spec
from .cfront import NULLS, CInputs, CUnsupported, field_region, pointee_region, region_size
from .rustfront import LitV
from .types import CInt, CPtr, CStruct, RChar, RFieldlessEnum, RFloat, RInt, TAny, Type
from .values import (StructV, BoolV, ClosureV, FunV, IntV, MsetV, OpaqueV, OptV, PtrV, RangeV, ResV, SeqV,
                     SetV, TupleV, UnitV, convert_int, ite_val, u64, val_eq)


class EvalError(Exception):
    pass


def _int_type(t: Type):
    if isinstance(t, (CInt, RInt)):
        return t.bits, t.signed
    if isinstance(t, RChar):           # a char is its code point, u32
        return 32, False
    return None


NEEDS_CBMC = "needs the CBMC back end"


def int_arith(op: str, a, b, require=None) -> IntV:
    """Integer arithmetic in contract terms: exact bit-vector operations of the operands' type
    (a literal operand takes the other operand's type; two literals are i64). These are
    mathematical terms, not C expressions: no undefined behaviour.

        a + b, a - b, a * b   wrapping (mod 2^bits)
        a / b, a % b          truncating division / remainder with the dividend's sign, signed or
                              unsigned by the type; MIN / -1 = MIN, MIN % -1 = 0 (Rust wrapping_div /
                              wrapping_rem); b != 0 is a side condition (`require`)
        a << k, a >> k        k any integer type, taken as unsigned (a negative k is huge): k >= bits
                              gives 0 (<<, unsigned >>) or the sign fill (signed >>, arithmetic)
        a & b, a | b, a ^ b   bitwise"""
    if op in ("<<", ">>"):
        if isinstance(a, LitV) and isinstance(b, LitV):
            a = IntV(z3.BitVecVal(a.value, 64), 64, True)
        if isinstance(a, LitV):
            a = IntV(z3.BitVecVal(a.value, b.bits), b.bits, b.signed)
        if isinstance(b, LitV):
            w = max(a.bits, 64)
            k = z3.BitVecVal(b.value % (1 << w), w)
        else:
            w = max(a.bits, b.bits)
            k = convert_int(b, w, False).term
        big = z3.UGE(k, z3.BitVecVal(a.bits, w))
        amt = z3.Extract(a.bits - 1, 0, k) if w > a.bits else k
        zero = z3.BitVecVal(0, a.bits)
        if op == "<<":
            r = z3.If(big, zero, a.term << amt)
        elif a.signed:
            r = z3.If(big, z3.If(a.term < 0, z3.BitVecVal(-1, a.bits), zero), a.term >> amt)
        else:
            r = z3.If(big, zero, z3.LShR(a.term, amt))
        return IntV(r, a.bits, a.signed)
    x, y = a.term, b.term
    if op in ("/", "%") and require is not None:
        require(y != 0, f"division by zero in a contract term ({op})")
    r = {"+": lambda: x + y, "-": lambda: x - y, "*": lambda: x * y,
         "/": lambda: x / y if a.signed else z3.UDiv(x, y),
         "%": lambda: z3.SRem(x, y) if a.signed else z3.URem(x, y),
         "&": lambda: x & y, "|": lambda: x | y, "^": lambda: x ^ y}[op]()
    return IntV(r, a.bits, a.signed)


class TermEval:
    def __init__(self, inputs: CInputs, N: int, pre_mem=None, post_mem=None, ret=None, regions=None):
        self.inputs = inputs
        self.args = inputs.args
        # `regions`: those of the outcome, e.g. heap blocks reachable from Return
        self.regions = inputs.regions if not regions else {**regions, **inputs.regions}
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
            elif isinstance(ft, CPtr):    # a pointer stored in the struct (cfront: pointee_region)
                key = field_region(p.region, path + (n,))
                self._require(p.off == 0, f"pointer field {key}: only the first struct of a region is modelled")
                fields[n] = PtrV(pointee_region(p.region, path + (n,)), z3.Select(mem[key], p.off),
                                 z3.Select(mem[key + NULLS], p.off), ft.elem, ft.const)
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
            if isinstance(t.ty, RFloat):
                raise CUnsupported(f"float cast {dsl.pretty(t)}: {NEEDS_CBMC}")
            v = self.ev(t.e, state)
            if isinstance(v, SeqV):   # same-width element reinterpretation (type-checked)
                return SeqV(v.arr, v.off, v.len, v.elem_bits, t.ty.elem.signed, v.kind, v.cap)
            if isinstance(t.ty, RChar) and isinstance(v, IntV) and v.bits == 8:
                v = IntV(v.term, 8, False)          # an 8-bit value as char: its byte, zero-extended
            bits, signed = _int_type(t.ty)
            if isinstance(v, LitV):
                return IntV(z3.BitVecVal(v.value, bits), bits, signed)
            return convert_int(v, bits, signed)
        if isinstance(t, dsl.Arith):
            a, b = self.ev(t.a, state), self.ev(t.b, state)
            if t.op not in ("<<", ">>"):
                a, b = self._pair(a, b)
            return int_arith(t.op, a, b, self._require)
        if isinstance(t, dsl.FloatConst):
            raise CUnsupported(f"float {dsl.pretty(t)}: {NEEDS_CBMC}")
        if isinstance(t, dsl.CStr):
            raise CUnsupported(f"NUL-terminated string {dsl.pretty(t)}: {NEEDS_CBMC}")
        if isinstance(t, dsl.StrN):               # a &str is its UTF-8 bytes: the n bytes at p
            p = self.ev(t.p, state)
            n = self.as_u64(self.ev(t.n, state))
            mem = self._memory(state)
            self._require(self.valid(p, n), f"{dsl.pretty(t)} must lie inside a valid region")
            return SeqV(mem[p.region], p.off, n, 8, False)
        if isinstance(t, dsl.CharOf):
            v = self.ev(t.e, state)
            if isinstance(v, LitV):
                if not (0 <= v.value <= 0x10FFFF and not 0xD800 <= v.value <= 0xDFFF):
                    self._require(z3.BoolVal(False), f"{dsl.pretty(t)}: not a Unicode scalar value")
                return IntV(z3.BitVecVal(v.value % (1 << 32), 32), 32, False)
            w = max(v.bits, 64)
            x = convert_int(v, w, v.signed).term
            c = lambda k: z3.BitVecVal(k, w)
            ok = z3.And(z3.ULE(x, c(0x10FFFF)), z3.Not(z3.And(z3.ULE(c(0xD800), x), z3.ULE(x, c(0xDFFF)))))
            if v.signed:
                ok = z3.And(x >= 0, ok)
            self._require(ok, f"{dsl.pretty(t)} must be a Unicode scalar value")
            return IntV(z3.Extract(31, 0, x), 32, False)
        if isinstance(t, dsl.EnumOf):             # an enum value is its discriminant, as i64
            if t.discs is None:
                raise EvalError(f"{dsl.pretty(t)}: enum {t.name} not declared")
            v = self.ev(t.e, state)
            v = IntV(z3.BitVecVal(v.value, 64), 64, True) if isinstance(v, LitV) else convert_int(v, 64, v.signed)
            self._require(z3.Or([v.term == z3.BitVecVal(d, 64) for d in t.discs]) if t.discs else z3.BoolVal(False),
                          f"{dsl.pretty(t)}: not a discriminant of {t.name}")
            return IntV(v.term, 64, True)
        if isinstance(t, dsl.EnumVariant):
            if t.disc is None:
                raise EvalError(f"{dsl.pretty(t)}: enum {t.name} not declared")
            return IntV(z3.BitVecVal(t.disc, 64), 64, True)
        if isinstance(t, dsl.EmptyVec):            # element width fixed when met (values._same_elems)
            return SeqV(z3.K(z3.BitVecSort(64), z3.BitVecVal(0, 8)), u64(0), u64(0), 8, False, "vec")
        if isinstance(t, dsl.NullOr):
            p = self.ev(t.p, state)
            c = z3.BoolVal(False) if p.region is None else z3.Not(p.null)
            return OptV(c, self._guarded(c, lambda: self._concrete_int(self.ev(t.e, state))))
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
        if isinstance(t, (dsl.SumOf, dsl.Strip, dsl.CountOf, dsl.SetOf, dsl.SortedOf)):
            seq = self.ev(t.s, state)
            if not isinstance(seq, SeqV):
                raise EvalError(f"{dsl.pretty(t)}: not a sequence")
            if isinstance(t, dsl.SumOf):
                return IntV(spec.seq_sum(seq, self.N), spec.WIDE, True)
            if isinstance(t, dsl.Strip):
                lz = spec.seq_lz(seq, self.N)
                return SeqV(seq.arr, seq.off + lz, seq.len - lz, seq.elem_bits, seq.elem_signed, seq.kind,
                            None if seq.cap is None else seq.cap - lz)
            if isinstance(t, dsl.SetOf):
                return SetV(seq)
            if isinstance(t, dsl.SortedOf):
                return MsetV(seq)
            v = self.ev(t.v, state)
            v = IntV(z3.BitVecVal(v.value, seq.elem_bits), seq.elem_bits, seq.elem_signed) if isinstance(v, LitV) \
                else convert_int(v, seq.elem_bits, seq.elem_signed)
            return IntV(spec.seq_count(seq, v.term, self.N), 64, False)
        if isinstance(t, (dsl.Reverse, dsl.Push, dsl.Init)):
            return self._reencode(t, state)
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
            if f.next is not None:     # stateful callback: the closure owns the context's state
                if ctx.region is None:
                    raise EvalError(f"{dsl.pretty(t)}: the context has no state")
                c = z3.Select(self._memory(state or "pre")[ctx.region], u64(0))
                return make_closure(f, ctx, c, isinstance(t, dsl.FrozenClosure))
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
            if isinstance(a, (LitV, IntV)) and isinstance(b, (LitV, IntV)) and LitV in (type(a), type(b)):
                a, b = self._pair(a, b)   # If(p, x, 0): the literal takes the other branch's type
            return ite_val(c, a, b)
        if isinstance(t, dsl.Unit):
            return UnitV()
        if isinstance(t, dsl.Len):                 # usize: the view's length (CBMC: `.len`)
            v = self.ev(t.s, state)
            if not isinstance(v, SeqV):
                raise CUnsupported(f"{dsl.pretty(t)}: Len of a non-sequence value")
            return IntV(v.len, 64, False)
        raise EvalError(f"cannot evaluate {t!r}")

    def _reencode(self, t, state):
        """Sequence re-encodings, exact for every length (bounded and unbounded alike), as
        new array views:
            Reverse(a, o, n) = (λk. a[o + n - 1 - k], 0, n)
            Push((a, o, n), x) = (a[o + n := x], o, n + 1)
            Init(a, o, n)    = (a, o, n - 1) if n > 0 else (a, o, 0)"""
        seq = self.ev(t.s, state)
        if not isinstance(seq, SeqV):
            raise EvalError(f"{dsl.pretty(t)}: not a sequence")
        if isinstance(t, dsl.Reverse):
            k = z3.BitVec("rev!k", 64)
            arr = z3.Lambda([k], z3.Select(seq.arr, seq.off + seq.len - 1 - k))
            return SeqV(arr, u64(0), seq.len, seq.elem_bits, seq.elem_signed, seq.kind)
        if isinstance(t, dsl.Push):
            x = self.ev(t.x, state)
            x = IntV(z3.BitVecVal(x.value, seq.elem_bits), seq.elem_bits, seq.elem_signed) if isinstance(x, LitV) \
                else convert_int(x, seq.elem_bits, seq.elem_signed)
            return SeqV(z3.Store(seq.arr, seq.off + seq.len, x.term), seq.off, seq.len + 1, seq.elem_bits,
                        seq.elem_signed, seq.kind)
        n = z3.If(seq.len == 0, u64(0), seq.len - 1)
        return SeqV(seq.arr, seq.off, n, seq.elem_bits, seq.elem_signed, seq.kind)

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
            return val_eq(self.ev(p.e, "pre"), self.ev(p.e, "post"), self.N, same_run=True)
        if isinstance(p, dsl.FrameOutside):
            return self._frame_outside(p)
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
        if isinstance(p, dsl.FalseP):
            return z3.BoolVal(False)
        raise EvalError(f"cannot evaluate predicate {p!r}")

    def _frame_outside(self, p: dsl.FrameOutside):
        """∀k < size. k ∉ [off, off + n) ⇒ post[k] = pre[k] for every region behind `p` (k ∈ [off, off+n)
        iff k - off <u n). Bounded (N an int): the cells k < N; unbounded: a quantifier over k."""
        ptr = self.ev(p.p, "pre")
        n = self.as_u64(self.ev(p.n, "pre"))
        pre, post = self._memory("pre"), self._memory("post")
        keys = [ptr.region] if ptr.region in self.regions else \
            [r for r, info in self.regions.items() if info.param == ptr.region]
        k = z3.BitVec("frame!k", 64)
        cs = []
        for r in keys:
            c = z3.Implies(z3.And(z3.ULT(k, region_size(self.regions, r)), z3.Not(z3.ULT(k - ptr.off, n))),
                           z3.Select(post[r], k) == z3.Select(pre[r], k))
            cs += [z3.substitute(c, (k, u64(j))) for j in range(self.N)] if self.N is not None else [z3.ForAll([k], c)]
        return z3.And(cs) if cs else z3.BoolVal(True)


def make_closure(f: FunV, ctx: OpaqueV, state=None, frozen: bool = False) -> ClosureV:
    """Closure(f, ctx) = λx. f(x, ctx) — the higher-order adapter of Example 3.

    With a stateful callback the value is the closure together with the context state c it owns
    (`state`): equal closures have equal states (FnMut), or, `frozen`, equal x -> G(x, c)."""
    decl = f.decl
    ret_bits = decl.range().size()
    if state is not None:
        desc = f"λx. {f.name}(x, {'ctx₀' if frozen else 'ctx'})"
        return ClosureV(lambda _i, args: None, desc, uf=(decl, ctx.term), ret_bits=ret_bits, state=state,
                        frozen=frozen)

    def call(_interp, args):
        conv = []
        for i, a in enumerate(args):
            a = a if not isinstance(a, LitV) else IntV(z3.BitVecVal(a.value, decl.domain(i).size()), decl.domain(i).size(), True)
            conv.append(convert_int(a, decl.domain(i).size(), a.signed).term)
        return IntV(decl(*conv, ctx.term), ret_bits, True)

    return ClosureV(call, f"λx. {f.name}(x, ctx)", uf=(decl, ctx.term), ret_bits=ret_bits)

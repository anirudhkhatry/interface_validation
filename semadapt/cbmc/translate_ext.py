"""C translation of the contract-language extensions (W1-dsl) for the CBMC back end.

`translate_ext(term, ctx)` returns the C expression of `term` when it is (or involves) an
extension -- floats, chars, strings, fieldless enums, `EmptyVec`, `NullOr`, `false`, and the
integer operators `* / % << >> & | ^` -- and None for everything that is the core translator's
job (`semadapt/cbmc/translate.py`). The core calls it **first** for every term (and
`ctype_ext` first for every type) and falls back to its own translation on None.

The translation is exact with respect to the z3 meaning (`semantics.int_arith`): contract terms
are mathematical, so no C undefined behaviour may leak in. Signed overflow is avoided by
computing in an unsigned type of at least 32 bits and converting back (two's complement
wrapping, as gcc and CBMC define the conversion); shifts by >= the width, `MIN / -1` and
division by zero are guarded explicitly; float -> integer casts saturate like Rust's `as`.

The context `ctx` provides
    ctx.c(t)        -> str    C expression of a subterm
    ctx.ctype(ty)   -> str    C type of a DSL / Rust type (core types: ints, `struct seq_T`,
                              Option structs `{ bool some; T val; }`)
    ctx.type_of(t)  -> Type   DSL type of a subterm in its context (TypeChecker; for
                              `EmptyVec` the element type the context fixes, when known)
    ctx.require(cond: str, msg: str)   optional: a side condition of the term (asserted by the
                              harness wherever the term is evaluated, like read validity)

Assumed from the shared conventions: `struct seq_u8 { const uint8_t *p; size_t len; }`
(strings are byte views), `bool sa_seq_eq_u8(p1, n1, p2, n2)` (spec_helpers.h), <stdint.h>,
<string.h> (strlen), <math.h> (fmod / fmodf).
"""
from __future__ import annotations

from .. import dsl
from ..types import (CInt, RBox, RChar, RFieldlessEnum, RFloat, RInt, ROption, RStr, RVec, TAny, Type,
                     is_int, rust_of, strip_ref)

NEW_INT_OPS = ("*", "/", "%", "<<", ">>", "&", "|", "^")
STR_VIEW = "struct seq_u8"


# ------------------------------------------------------------------ types


def int_ctype(bits: int, signed: bool) -> str:
    if bits == 128:
        return "__int128" if signed else "unsigned __int128"
    return f"{'' if signed else 'u'}int{bits}_t"


def _uwide(bits: int) -> str:
    """Unsigned type for wrapping arithmetic on `bits`-bit values: at least `unsigned int`, so
    the integer promotions never bring a signed `int` (and its overflow UB) back in."""
    return int_ctype(max(bits, 32), False)


def ctype_ext(ty: Type, ctx=None) -> str | None:
    """C type of an extension type; None for the core's types."""
    ty = rust_of(ty)
    if isinstance(ty, RFloat):
        return "float" if ty.bits == 32 else "double"
    if isinstance(ty, RChar):
        return "uint32_t"
    if isinstance(ty, RStr):
        return STR_VIEW
    if isinstance(ty, RFieldlessEnum):
        return "int64_t"
    if isinstance(ty, RBox) and ctx is not None:
        return ctx.ctype(ty.inner)
    return None


def _int_of(ty: Type):
    """(bits, signed) of an integer-valued DSL type; TAny (literals only) is i64, as in z3."""
    ty = rust_of(strip_ref(ty))
    if is_int(ty):
        return ty.bits, ty.signed
    if isinstance(ty, RChar):
        return 32, False
    if isinstance(ty, RFieldlessEnum):
        return 64, True
    if isinstance(ty, TAny):
        return 64, True
    return None


def _is_float(ty) -> bool:
    return isinstance(rust_of(strip_ref(ty)), RFloat)


def _float_ctype(*tys) -> str:
    for ty in tys:
        ty = rust_of(strip_ref(ty))
        if isinstance(ty, RFloat) and ty.bits:
            return "float" if ty.bits == 32 else "double"
    return "double"


def _require(ctx, cond: str, msg: str):
    req = getattr(ctx, "require", None)
    if req is not None:
        req(cond, msg)


# ------------------------------------------------------------------ terms


def translate_ext(term, ctx) -> str | None:
    t = term
    if isinstance(t, dsl.FloatConst):
        text = repr(float(t.value))
        return f"({text}f)" if isinstance(t.ty, RFloat) and t.ty.bits == 32 else f"({text})"
    if isinstance(t, dsl.Const) and isinstance(t.ty, RChar):
        return f"((uint32_t){t.value}u)"
    if isinstance(t, dsl.FalseP):
        return "0"
    if isinstance(t, dsl.Arith):
        return _arith(t, ctx)
    if isinstance(t, dsl.Cmp):
        return _cmp(t, ctx)
    if isinstance(t, dsl.Cast):
        return _cast(t, ctx)
    if isinstance(t, dsl.CharOf):
        e = ctx.c(t.e)
        bits, signed = _int_of(ctx.type_of(t.e))
        w = int_ctype(max(bits, 64), signed)
        x = f"(({w})({e}))"
        _require(ctx, f"({x} >= 0 && {x} <= 0x10FFFF && ({x} < 0xD800 || {x} > 0xDFFF))",
                 f"{dsl.pretty(t)} must be a Unicode scalar value")
        return f"((uint32_t){x})"
    if isinstance(t, dsl.CStr):
        p = ctx.c(t.p)
        return f"(({STR_VIEW}){{ (const uint8_t *)({p}), strlen((const char *)({p})) }})"
    if isinstance(t, dsl.StrN):
        p, n = ctx.c(t.p), ctx.c(t.n)
        _require(ctx, f"__CPROVER_r_ok({p}, {n})", f"{dsl.pretty(t)} must lie inside a valid region")
        return f"(({STR_VIEW}){{ (const uint8_t *)({p}), (size_t)({n}) }})"
    if isinstance(t, dsl.EnumOf):
        bits, signed = _int_of(ctx.type_of(t.e))
        x = f"((int64_t)({int_ctype(bits, signed)})({ctx.c(t.e)}))"
        discs = t.discs or ()
        cond = " || ".join(f"{x} == {_i64(d)}" for d in discs) or "0"
        _require(ctx, f"({cond})", f"{dsl.pretty(t)}: not a discriminant of {t.name}")
        return x
    if isinstance(t, dsl.EnumVariant):
        if t.disc is None:
            return None
        return f"({_i64(t.disc)})"
    if isinstance(t, dsl.EmptyVec):
        ty = strip_ref(ctx.type_of(t))
        if isinstance(ty, RVec) and not isinstance(ty.elem, TAny):
            return f"(({ctx.ctype(ty)}){{ 0 }})"
        return f"(({STR_VIEW}){{ 0 }})"
    if isinstance(t, dsl.NullOr):
        opt = ctx.ctype(ROption(rust_of(ctx.type_of(t.e))))
        p = ctx.c(t.p)
        return f"(({p}) != 0 ? ({opt}){{ .some = 1, .val = {ctx.c(t.e)} }} : ({opt}){{ .some = 0 }})"
    return None


def _i64(v: int) -> str:
    if v == -(1 << 63):
        return "INT64_MIN"
    return f"((int64_t){v}LL)"


def _arith(t: dsl.Arith, ctx) -> str | None:
    ty = ctx.type_of(t)
    if _is_float(ty):
        ft = _float_ctype(ty)
        a, b = f"(({ft})({ctx.c(t.a)}))", f"(({ft})({ctx.c(t.b)}))"
        if t.op == "%":                          # Rust % on floats is fmod (sign of the dividend)
            return f"({'fmodf' if ft == 'float' else 'fmod'}({a}, {b}))"
        return f"(({ft})({a} {t.op} {b}))"
    if t.op not in NEW_INT_OPS:
        return None                              # + / - on integers: the core's
    bits, signed = _int_of(ty)
    T, U = int_ctype(bits, signed), _uwide(bits)
    a = f"(({T})({ctx.c(t.a)}))"
    if t.op in ("<<", ">>"):
        kb, _ = _int_of(ctx.type_of(t.b))
        K = "unsigned __int128" if kb == 128 else "uint64_t"
        k = f"(({K})({ctx.c(t.b)}))"             # a negative amount is huge: >= bits
        if t.op == "<<":
            return f"({k} >= {bits} ? ({T})0 : ({T})(({U}){a} << {k}))"
        fill = f"({a} < 0 ? ({T})-1 : ({T})0)" if signed else f"({T})0"
        return f"({k} >= {bits} ? {fill} : ({T})({a} >> {k}))"
    b = f"(({T})({ctx.c(t.b)}))"
    if t.op == "*":
        return f"(({T})(({U}){a} * ({U}){b}))"
    if t.op in ("&", "|", "^"):
        return f"(({T})({a} {t.op} {b}))"
    _require(ctx, f"{b} != 0", f"division by zero in a contract term ({dsl.pretty(t)})")
    if t.op == "/":
        if signed:                               # MIN / -1 wraps to MIN (z3 bvsdiv), never traps
            return f"({b} == 0 ? ({T})0 : {b} == -1 ? ({T})(({U})0 - ({U}){a}) : ({T})({a} / {b}))"
        return f"({b} == 0 ? ({T})0 : ({T})({a} / {b}))"
    if signed:                                   # MIN % -1 = 0 (z3 bvsrem)
        return f"({b} == 0 || {b} == -1 ? ({T})0 : ({T})({a} % {b}))"
    return f"({b} == 0 ? ({T})0 : ({T})({a} % {b}))"


def _cmp(t: dsl.Cmp, ctx) -> str | None:
    ta, tb = ctx.type_of(t.a), ctx.type_of(t.b)
    if _is_float(ta) or _is_float(tb):          # compare in the operands' float type (0.1 vs 0.1f32)
        ft = _float_ctype(ta, tb)
        return f"((({ft})({ctx.c(t.a)})) {t.op} (({ft})({ctx.c(t.b)})))"
    sa, sb = rust_of(strip_ref(ta)), rust_of(strip_ref(tb))
    if isinstance(sa, RStr) or isinstance(sb, RStr):
        a, b = ctx.c(t.a), ctx.c(t.b)
        eq = f"sa_seq_eq_u8(({a}).p, ({a}).len, ({b}).p, ({b}).len)"
        return eq if t.op == "==" else f"(!{eq})"
    if isinstance(sa, (RChar, RFieldlessEnum)) or isinstance(sb, (RChar, RFieldlessEnum)):
        T = "uint32_t" if isinstance(sa, RChar) or isinstance(sb, RChar) else "int64_t"
        return f"((({T})({ctx.c(t.a)})) {t.op} (({T})({ctx.c(t.b)})))"
    return None


def _cast(t: dsl.Cast, ctx) -> str | None:
    src, dst = rust_of(strip_ref(ctx.type_of(t.e))), t.ty
    e = ctx.c(t.e)
    if isinstance(dst, RChar):
        if isinstance(src, RChar):
            return f"((uint32_t)({e}))"
        return f"((uint32_t)(uint8_t)({e}))"     # a byte as char (Rust: u8 as char)
    if isinstance(dst, RFloat):
        return f"(({_float_ctype(dst)})({e}))"   # int -> float rounds to nearest, as in Rust
    if isinstance(src, RFloat) and isinstance(dst, (RInt, CInt)):
        return _float_to_int(e, _float_ctype(src), dst.bits, dst.signed)
    if isinstance(src, (RChar, RFieldlessEnum)) and is_int(dst):
        return f"(({int_ctype(dst.bits, dst.signed)})({e}))"
    return None


def _float_to_int(e: str, ft: str, bits: int, signed: bool) -> str:
    """Rust's saturating `f as iN/uN`: NaN -> 0, out of range -> MIN / MAX, else truncation."""
    T = int_ctype(bits, signed)
    hi = 1 << (bits - 1 if signed else bits)            # first value above MAX, a power of two
    lo = -(1 << (bits - 1)) if signed else 0
    mx = f"(({T})(({_uwide(bits)})~({_uwide(bits)})0 >> {1 if signed else 0}))" if bits >= 64 else str(hi - 1)
    mn = (f"(-{mx} - 1)" if signed else "0") if bits >= 64 else str(lo)
    x = f"(({ft})({e}))"
    return (f"({x} != {x} ? ({T})0 : {x} >= {float(hi)!r} ? ({T}){mx} : "
            f"{x} <= {float(lo)!r} ? ({T}){mn} : ({T}){x})")

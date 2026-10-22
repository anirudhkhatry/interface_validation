"""Conservative interval analysis of z3 bit-vector terms.

Used to discharge overflow side conditions without the solver: proving that a sum of
k sign-extended 32-bit values cannot overflow 64 bits is easy by intervals but costly by
bit-blasting, and these checks occur once per loop iteration on every path.
"""
from __future__ import annotations

import z3

_cache: dict = {}


def _full(bits, signed):
    return (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if signed else (0, (1 << bits) - 1)


def srange(t) -> tuple[int, int]:
    """Signed interval of `t` (as a two's-complement value)."""
    return _range(t, True)


def urange(t) -> tuple[int, int]:
    return _range(t, False)


def _range(t, signed):
    key = (t.get_id(), signed)
    if key in _cache:
        return _cache[key]
    r = _compute(t, signed)
    lo, hi = _full(t.size(), signed)
    r = (max(r[0], lo), min(r[1], hi))
    if len(_cache) > 200000:
        _cache.clear()
    _cache[key] = r
    return r


def _fits(r, bits, signed):
    lo, hi = _full(bits, signed)
    return lo <= r[0] and r[1] <= hi


def _compute(t, signed):
    bits = t.size()
    full = _full(bits, signed)
    if z3.is_bv_value(t):
        v = t.as_long()
        if signed and v >= 1 << (bits - 1):
            v -= 1 << bits
        return (v, v)
    k = t.decl().kind()
    ch = t.children()
    if k == z3.Z3_OP_SIGN_EXT:
        inner = _range(ch[0], True)
        if signed:
            return inner
        return inner if inner[0] >= 0 else full
    if k == z3.Z3_OP_ZERO_EXT:
        inner = _range(ch[0], False)
        if not signed:
            return inner
        return inner if _fits(inner, bits, True) else full
    if k == z3.Z3_OP_ITE:
        a, b = _range(ch[1], signed), _range(ch[2], signed)
        return (min(a[0], b[0]), max(a[1], b[1]))
    if k in (z3.Z3_OP_BADD, z3.Z3_OP_BSUB, z3.Z3_OP_BMUL):
        rs = [_range(c, signed) for c in ch]
        acc = rs[0]
        for r in rs[1:]:
            if k == z3.Z3_OP_BADD:
                acc = (acc[0] + r[0], acc[1] + r[1])
            elif k == z3.Z3_OP_BSUB:
                acc = (acc[0] - r[1], acc[1] - r[0])
            else:
                ps = [acc[0] * r[0], acc[0] * r[1], acc[1] * r[0], acc[1] * r[1]]
                acc = (min(ps), max(ps))
            if not _fits(acc, bits, signed):
                return full  # wrapped: no information
        return acc
    if k == z3.Z3_OP_EXTRACT:
        hi, lo = t.params()
        inner = ch[0]
        if lo == 0:
            r = _range(inner, signed)
            if _fits(r, bits, signed):
                return r
        return full
    return full


def add_no_overflow(x, y, signed) -> bool:
    """True if x + y provably does not overflow/underflow (False = unknown)."""
    rx, ry = _range(x, signed), _range(y, signed)
    return _fits((rx[0] + ry[0], rx[1] + ry[1]), x.size(), signed)


def sub_no_overflow(x, y, signed) -> bool:
    rx, ry = _range(x, signed), _range(y, signed)
    return _fits((rx[0] - ry[1], rx[1] - ry[0]), x.size(), signed)


def mul_no_overflow(x, y, signed) -> bool:
    rx, ry = _range(x, signed), _range(y, signed)
    ps = [rx[0] * ry[0], rx[0] * ry[1], rx[1] * ry[0], rx[1] * ry[1]]
    return _fits((min(ps), max(ps)), x.size(), signed)


def no_overflow(op, x, y, signed) -> bool:
    return {"+": add_no_overflow, "-": sub_no_overflow, "*": mul_no_overflow}[op](x, y, signed)

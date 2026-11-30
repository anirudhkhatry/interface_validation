"""C values held as Rust values: the default Rust type of a C scalar, C char data as Rust bytes,
the value sets of float migration types, the scalar leaves of a structural Rust type walked against
its C type, and the z3 meaning of structural subtyping. Registers the C→Rust hooks of mtypes.core."""
from __future__ import annotations

from dataclasses import dataclass

import z3

from ...types import CFloat, CInt, CPtr, Type
from ..core import MigType, _to_fp, register
from .csem import c_bits, c_convert, in_c, relation_formula, src_leaves, _src_var
from .rtypes import _FLOATS, _RINTS, TK, RComp, T, _tgt_var, compat, opaque_coerces, parse_rtype, rint_bits
from ..core import counterexample, subtype_formula
from .rtypes import leaf_label


def default_rust(t: Type) -> str:
    """The Rust type a C scalar maps to by default (⌈·⌉ of a cast, a literal's own type)."""
    if isinstance(t, CInt):
        if t.boolean:
            return "bool"
        return f"{'i' if t.signed else 'u'}{c_bits(t)}"
    if isinstance(t, CFloat):
        return "f32" if t.bits == 32 else "f64"
    return str(t)


def _bytes(ctype, comp: RComp) -> bool:
    return isinstance(ctype, CInt) and ctype.bits == 8 and not ctype.boolean and comp.text in ("u8", "i8")


def value_set(ctype, comp) -> tuple | None:
    """The values a float migration type allows, as ("int", bits, signed) or ("float", mantissa):
    the C type's values that the Rust type holds exactly. None if neither side is a float."""
    rf = _FLOATS.get(comp.text)
    cf = {32: 24, 64: 53, 80: 64, 128: 113}.get(ctype.bits) if isinstance(ctype, CFloat) else None
    if rf is None and cf is None:
        return None
    if isinstance(ctype, CInt):
        b = c_bits(ctype)
        return ("int", min(b, rf + (1 if ctype.signed else 0)) if rf is not None else b, ctype.signed)
    if cf is not None and rf is not None:
        return ("float", min(cf, rf))
    return ("float", cf)                       # a C float with an integer Rust type: not a fit


def value_set_within(a, b) -> bool:
    if a is None or b is None:
        return a == b
    if a[0] == "int" and b[0] == "float":
        return a[1] - (1 if a[2] else 0) <= b[1]
    if a[0] == "float" and b[0] == "float":
        return a[1] <= b[1]
    if a[0] == "int" and b[0] == "int":
        return a[2] == b[2] and a[1] <= b[1] or (not a[2] and b[2] and a[1] < b[1])
    return False


def float_mismatch(ctype_a, comp_a, ctype_b, comp_b) -> str | None:
    """Why the values of a float migration type do not fit another (None if they do)."""
    if not (comp_a.float or comp_b.float):
        return None
    if comp_a.float and not comp_b.float:
        return f"{comp_a.text} values do not fit {comp_b.text} (a float → integer conversion truncates)"
    if not comp_a.float:                       # an integer into a float: exact if the mantissa holds it
        if not comp_a.scalar or comp_a.text in ("bool", "char"):
            return f"target types {comp_a.text} and {comp_b.text} are incompatible"
        bits = min(c_bits(ctype_a) if isinstance(ctype_a, CInt) else 128, rint_bits(comp_a.text))
        va = ("int", bits, _RINTS[comp_a.text][1])
    else:
        va = value_set(ctype_a, comp_a)
    vb = value_set(ctype_b, comp_b)
    if not value_set_within(va, vb):
        return f"{comp_a.text} values ({ctype_a}) do not all fit {comp_b.text} (precision is lost)"
    return None


@dataclass(frozen=True)
class Leaf:
    path: tuple        # constructor steps from the root, e.g. ("&", "[]")
    comp: RComp        # the scalar Rust type
    ctype: object      # the C type of the source value at this position (None: unknown)
    wrap: bool = False  # bytes of a str: x' = x mod 256 (the C char reinterpreted)


_STEP = {TK.REF: "&", TK.BOX: "box", TK.RC: "box", TK.RAW: "ptr", TK.SLICE: "[]", TK.VEC: "[]",
         TK.ARRAY: "[]", TK.OPT: "?", TK.CELL: "cell"}


def _pointee(ctype):
    return ctype.elem if isinstance(ctype, CPtr) else ctype


def _leaves(t: T, ctype, path: tuple):
    if t.kind == TK.SCALAR:
        yield Leaf(path, RComp(t.name), ctype)
    elif t.kind in (TK.STR, TK.STRING):
        yield Leaf(path + ("[]",), RComp("u8"), _pointee(ctype), True)
    elif t.kind == TK.OPT:
        yield from _leaves(t.inner, ctype, path + ("?",))
    elif t.kind == TK.CELL:
        yield from _leaves(t.inner, ctype, path + ("cell",))
    elif t.kind in (TK.REF, TK.BOX, TK.RAW, TK.RC):
        # `&str` / `&[T]` / `&T`: the reference consumes the C pointer
        # (`str` below a reference takes the C pointer's elements itself)
        yield from _leaves(t.inner, ctype if t.inner.kind == TK.STR else _pointee(ctype), path + (_STEP[t.kind],))
    elif t.kind in (TK.SLICE, TK.VEC, TK.ARRAY):
        # an owned sequence (`Vec<T>`, `[T; N]`) consumes the C pointer (or array) it stands for;
        # below a reference (`&[T]`, `&[T; N]`) the reference already did
        inner_c = _pointee(ctype) if t.kind in (TK.VEC, TK.ARRAY) and isinstance(ctype, CPtr) else ctype
        yield from _leaves(t.inner, inner_c, path + ("[]",))


def nominals(t: T, ctype, path: tuple = ()):
    """(path, named type, C type at that position) for every named type in a tree, matched
    against the C type like `_leaves` (used to check struct mappings)."""
    if t.kind == TK.NAMED:
        yield path, t, ctype
    elif t.kind == TK.OPT:
        yield from nominals(t.inner, ctype, path + ("?",))
    elif t.kind == TK.CELL:
        yield from nominals(t.inner, ctype, path + ("cell",))
    elif t.kind in (TK.REF, TK.BOX, TK.RAW, TK.RC):
        yield from nominals(t.inner, ctype if t.inner.kind == TK.STR else _pointee(ctype), path + (_STEP[t.kind],))
    elif t.kind in (TK.SLICE, TK.VEC, TK.ARRAY):
        inner_c = _pointee(ctype) if t.kind in (TK.VEC, TK.ARRAY) and isinstance(ctype, CPtr) else ctype
        yield from nominals(t.inner, inner_c, path + ("[]",))


def _leaf_type(l: Leaf, name: str) -> MigType:
    src = ((name, l.ctype if l.ctype is not None else C_INT_ANY),)
    rel = None
    if l.wrap:
        bits = _RINTS[l.comp.text][0]
        rel = f"{name}' == {name} % {1 << bits}"
    return MigType(src, ((name + "'", l.comp),), rel, l.comp.text)


C_INT_ANY = CInt(64, True)   # an unknown C source for a leaf: any 64-bit value


def _leaf_pairs(a: MigType, b: MigType):
    la = {l.path: (i, l) for i, l in enumerate(a.leaves())}
    lb = {l.path: (i, l) for i, l in enumerate(b.leaves())}
    for pa, pb, inv in compat(a.tree, b.tree).pairs:
        if pa in la and pb in lb:
            yield la[pa], lb[pb], inv


def _same_storage(la: Leaf, lb: Leaf) -> tuple:
    """A `void *` (or unknown) pointee takes the C type of the other side: the same memory seen
    through a typed pointer."""
    ca, cb = la.ctype, lb.ctype
    if not isinstance(ca, CInt) and isinstance(cb, CInt):
        la = Leaf(la.path, la.comp, cb, la.wrap)
    elif not isinstance(cb, CInt) and isinstance(ca, CInt):
        lb = Leaf(lb.path, lb.comp, ca, lb.wrap)
    return la, lb


def _structural_formula(a: MigType, b: MigType, bounds_a: list, bounds_b: list, tag: str):
    parts = []
    for k, ((ia, la), (ib, lb), inv) in enumerate(_leaf_pairs(a, b)):
        la, lb = _same_storage(la, lb)
        ta, tb = _leaf_type(la, "v"), _leaf_type(lb, "v")
        parts.append(subtype_formula(ta, tb, [bounds_a[ia]], [bounds_b[ib]], f"{tag}.{k}"))
        if inv:
            parts.append(subtype_formula(tb, ta, [bounds_b[ib]], [bounds_a[ia]], f"{tag}.{k}r"))
    return z3.And(*parts) if parts else z3.BoolVal(True)


def _structural_counterexample(a: MigType, b: MigType) -> dict | None:
    for (_, la), (_, lb), inv in _leaf_pairs(a, b):
        la, lb = _same_storage(la, lb)
        ta, tb = _leaf_type(la, "v"), _leaf_type(lb, "v")
        for x, y in ((ta, tb), (tb, ta)) if inv else ((ta, tb),):
            cx = counterexample(x, y)
            if cx is not None:
                return {f"{leaf_label(la.path)} (as {x.tgt_text} → {y.tgt_text})": cx.get("v")}
    return None


def identity_parts(comp, ctype, xs, ys) -> list:
    """The identity relation of one C value and one Rust component (Side.holds)."""
    parts = []
    if comp.float and z3.is_fp(ys[0]):
        # identity on floats: the Rust value is the C value, exactly (rounding back gives it
        # again; NaN, ±∞ and ±0 included — `==` here is IEEE identity, not IEEE equality)
        y, x = ys[0], xs[0]
        if z3.is_fp(x):
            parts += [y == _to_fp(x, y.sort()), _to_fp(y, x.sort()) == x]
        else:
            parts += [y == _to_fp(x, y.sort()), z3.fpIsNormal(y) | z3.fpIsZero(y) | z3.fpIsSubnormal(y),
                      z3.fpToReal(y) == z3.ToReal(x)]
    elif comp.scalar and _bytes(ctype, comp):
        # C `char` data are bytes (signedness is implementation-defined): an 8-bit Rust
        # integer holds the same byte, `c as u8`
        lo, hi = comp.bounds
        parts.append(ys[0] == z3.If(xs[0] < lo, xs[0] + 256,
                                    z3.If(xs[0] > hi, xs[0] - 256, xs[0])))
    elif comp.scalar:
        parts.append(ys[0] == xs[0])
    return parts


def _convert_flow(x, frm, to):
    """C's conversion on a copy into a different C arithmetic type (`long l = i;`)."""
    return c_convert(x, frm, to) if isinstance(to, (CInt, CFloat)) else x


def _comparable(x, y) -> bool:
    """Two C source types a flow can compare: equal, both arithmetic, or both pointers."""
    return not (x != y and not (isinstance(x, (CInt, CFloat)) and isinstance(y, (CInt, CFloat)))
                and not (isinstance(x, CPtr) and isinstance(y, CPtr)))


register(src_leaves=src_leaves, src_var=_src_var, tgt_var=_tgt_var, in_src=in_c, convert=c_convert,
         convert_flow=_convert_flow, comp=RComp, relation=relation_formula, identity=identity_parts,
         tree=parse_rtype, leaves=lambda tree, ctype: _leaves(tree, ctype, ()),
         tree_mismatch=lambda a, b: compat(a, b).reason, comparable=_comparable,
         float_mismatch=float_mismatch, coerces=opaque_coerces,
         structural_formula=_structural_formula, structural_counterexample=_structural_counterexample)

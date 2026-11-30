"""Migration types ⟨x : T ↦ x′ : T′ | ψ(x, x′)⟩ and their meaning (docs/migration_types (1).pdf §1).

The source side is a tuple of named C values (one for an ordinary slot, all parameters for a
non-positional signature); the target side is a tuple of named Rust components. `rel` is ψ as text
(None = identity, only for one scalar source and one scalar target). Each component has a category:
scalar targets (integers, bool, char) denote integer ranges; every other Rust type is *opaque*: two
opaque components agree only if their types are spelled the same.

Relation syntax: C-like predicates over the source names (fields as `p.x`) and the target names;
for a single unnamed target component the target is written with a prime, `flag'`:
    "flag' == (flag != 0)"        "p.x == x && p.y == y"
"""
from __future__ import annotations

import ast
import functools
import re
from dataclasses import dataclass
from enum import StrEnum

import z3

from ..types import CFloat, CInt, CPtr, CStruct, Type, leaf_paths


class MTypeError(Exception):
    pass


# ------------------------------------------------------------------ target base types

_RINTS = {f"{s}{b}": (b, s == "i") for s in "iu" for b in (8, 16, 32, 64, 128)}
_RINTS.update({"usize": (64, False), "isize": (64, True)})   # width from TARGET (rint_bits)

# The target's data model: "lp64" (default; 64-bit Linux/macOS) or "ilp32" (32-bit). It sets C's
# data-model-dependent integers (long, size_t, ptrdiff_t: CInt.model == "long") and Rust's
# usize/isize together, so size_t ↦ usize stays an identity on either target. Set it before
# lowering (`set_target`); `python3 -m semadapt.mtypes ... --target ilp32`.
TARGET = {"model": "lp64"}


def set_target(model: str):
    if model not in ("lp64", "ilp32"):
        raise MTypeError(f"unknown data model {model!r} (lp64 or ilp32)")
    TARGET["model"] = model


def pointer_bits() -> int:
    return 32 if TARGET["model"] == "ilp32" else 64


def c_bits(t) -> int:
    """The width of a C integer type on the target."""
    return 32 if getattr(t, "model", "") == "long" and TARGET["model"] == "ilp32" else t.bits


def rint_bits(text: str) -> int:
    return pointer_bits() if text in ("usize", "isize") else _RINTS[text][0]


_FLOATS = {"f32": 24, "f64": 53}   # mantissa bits (with the implicit one)

# IEEE 754 values (rounding, ±0, ±∞, NaN) for float migration types and float relations: z3's
# floating-point theory, round-to-nearest-even as in C (default rounding mode) and Rust
RNE = z3.RNE()


def fp_sort_c(t):
    return {32: z3.Float32(), 64: z3.Float64(), 80: z3.FPSort(15, 64), 128: z3.Float128()}[t.bits]


def fp_sort_r(text: str):
    return {"f32": z3.Float32(), "f64": z3.Float64()}[text]


def _src_var(name: str, t):
    return z3.FP(name, fp_sort_c(t)) if isinstance(t, CFloat) else z3.Int(name)


def _tgt_var(name: str, comp):
    return z3.FP(name, fp_sort_r(comp.text)) if comp.float else z3.Int(name)


def _to_fp(e, sort):
    """An integer or float term as a float of `sort` (rounded to nearest even)."""
    if z3.is_fp(e):
        return e if e.sort() == sort else z3.fpToFP(RNE, e, sort)
    return z3.fpToFP(RNE, z3.ToReal(_as_int(e)), sort)


def _wider(*sorts):
    """The widest of some float sorts."""
    return max(sorts, key=lambda q: q.ebits() + q.sbits())


def model_value(m, v):
    """A model value as Python data: an int, a float (`nan`, `inf` included)."""
    x = m.eval(v, model_completion=True)
    if z3.is_fp_value(x):
        if x.isNaN():
            return float("nan")
        if x.isInf():
            return float("-inf") if x.isNegative() else float("inf")
        r = m.eval(z3.fpToReal(x), model_completion=True).as_fraction()
        return -0.0 if x.isZero() and x.isNegative() else float(r)
    return x.as_long()


@dataclass(frozen=True)
class RComp:
    """One target component: `text` is its Rust type; lo/hi its value range (None: opaque)."""
    text: str

    @property
    def float(self) -> bool:
        return self.text in _FLOATS

    @property
    def scalar(self) -> bool:
        return self.text in _RINTS or self.text in ("bool", "char")

    @property
    def bounds(self) -> tuple[int, int] | None:
        if self.text in _RINTS:
            bits, signed = rint_bits(self.text), _RINTS[self.text][1]
            return (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if signed else (0, (1 << bits) - 1)
        if self.text == "bool":
            return 0, 1
        if self.text == "char":
            return 0, 0x10FFFF
        return None


def c_bounds(t: Type) -> tuple[int, int] | None:
    if isinstance(t, CInt):
        b = c_bits(t)
        return (-(1 << (b - 1)), (1 << (b - 1)) - 1) if t.signed else (0, (1 << b) - 1)
    return None


def default_rust(t: Type) -> str:
    """The Rust type a C scalar maps to by default (⌈·⌉ of a cast, a literal's own type)."""
    if isinstance(t, CInt):
        if t.boolean:
            return "bool"
        return f"{'i' if t.signed else 'u'}{c_bits(t)}"
    if isinstance(t, CFloat):
        return "f32" if t.bits == 32 else "f64"
    return str(t)


def _split_top(s: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for i, ch in enumerate(s):
        if ch in "(<[":
            depth += 1
        elif ch in ")]" or (ch == ">" and not (i > 0 and s[i - 1] == "-")):   # `->` is no bracket
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def parse_target(text: str, default_name: str) -> tuple:
    """`"usize"` -> ((default_name', usize),); `"(x: i32, y: i32)"` -> ((x, i32), (y, i32));
    `"(i32, i32)"` -> ((default_name_0, i32), (default_name_1, i32))."""
    text = text.strip()
    if text.startswith("(") and text.endswith(")") and text != "()":
        items = _split_top(text[1:-1])
        comps = []
        for i, it in enumerate(items):
            m = re.match(r"^([A-Za-z_]\w*)\s*:(?!:)\s*(.+)$", it)
            name, ty = (m.group(1), m.group(2)) if m else (f"{default_name}_{i}", it)
            comps.append((name, RComp(ty.strip())))
        return tuple(comps)
    return ((default_name + "'", RComp(text)),)


# ------------------------------------------------------------------ migration types


@dataclass(frozen=True)
class MigType:
    src: tuple          # ((name, C Type), ...)
    tgt: tuple          # ((name, RComp), ...)
    rel: str | None = None
    tgt_text: str = ""  # as proposed (for printing)

    @property
    def identity(self) -> bool:
        return self.rel is None

    def floor(self) -> RComp | None:
        """⌊τ⌋: the target type, when it is a single component."""
        return self.tgt[0][1] if len(self.tgt) == 1 else None

    @property
    def structural(self) -> bool:
        """An identity type of one C value whose target is not a scalar (`&[i32]`,
        `Option<Box<Node>>`, …): its meaning is element-wise (see `leaves`, `compat`)."""
        return (self.identity and len(self.src) == 1 and len(self.tgt) == 1 and not self.tgt[0][1].scalar
                and not self.tgt[0][1].float)        # floats compare by value set (float_mismatch)

    @property
    def tree(self):
        return parse_rtype(self.tgt[0][1].text) if len(self.tgt) == 1 else None   # memoised below

    def leaves(self) -> list:
        """The scalar leaves of a structural type, in a fixed order: [Leaf]."""
        if not self.structural:
            return []
        return list(_leaves(self.tree, self.src[0][1], ()))

    def bound_slots(self) -> list:
        """One RComp per symbolic (lo, hi) pair of the SMT encoding: the components of a flat
        type, the scalar leaves of a structural one (opaque components have none)."""
        if self.structural:
            return [l.comp for l in self.leaves()]
        return [c for _, c in self.tgt]

    def __str__(self):
        srcs = ", ".join(str(t) for _, t in self.src)
        srcs = srcs if len(self.src) == 1 else f"({srcs})"
        if self.identity:
            return f"{srcs} ↦ {self.tgt_text or self.tgt[0][1].text}"
        names = ", ".join(n for n, _ in self.src)
        tn = ", ".join(n for n, _ in self.tgt)
        return f"⟨{names} : {srcs} ↦ {tn} : {self.tgt_text} | {self.rel}⟩"


def make(src: tuple, target_text: str, rel: str | None = None) -> MigType:
    name = src[0][0] if len(src) == 1 else "args"
    tgt = parse_target(target_text, name)
    if rel is None and not (len(src) == 1 and len(tgt) == 1):
        raise MTypeError(f"`{target_text}` for ({', '.join(n for n, _ in src)}) needs a relation")
    mt = MigType(tuple(src), tgt, rel, target_text.strip())
    if rel is not None:
        # read the relation now, so one it cannot express makes the proposal invalid at load time
        # (it would otherwise be read only when a constraint uses the slot, or never)
        xs = [_src_var(f"make!c!{ln}", lt) for n, t in mt.src for ln, lt in src_leaves(n, t)]
        ys = [_tgt_var(f"make!r!{n}", c) for n, c in mt.tgt]
        try:
            Side(mt, xs, ys, concrete_bounds(mt)).holds()
        except MTypeError:
            raise
        except (z3.Z3Exception, TypeError, ValueError, KeyError) as e:
            raise MTypeError(f"relation `{rel}` does not type-check: {e}")
    return mt


def ceil(comp: RComp, ctype: Type, name: str = "v") -> MigType:
    """⌈T′⌉_T: the identity migration type of target type T′ for a source of type T."""
    return MigType(((name, ctype),), ((name + "'", comp),), None, comp.text)


# ------------------------------------------------------------------ meaning as z3


def src_leaves(name: str, t: Type) -> list:
    """[(z3 name, C leaf type)] of a source value: a struct is its integer leaves."""
    if isinstance(t, CStruct):
        return [(".".join((name,) + p), lt) for p, lt in leaf_paths(t)]
    return [(name, t)]


def in_c(var, t: Type):
    b = c_bounds(t)
    return z3.BoolVal(True) if b is None else z3.And(b[0] <= var, var <= b[1])


def c_convert(x, frm: Type, to: Type):
    """The C conversion of `x` of type `frm` to type `to` (a no-op if it fits): integers wrap,
    floats round to nearest even, a float → integer conversion truncates (C leaves NaN and
    out-of-range values undefined; here they give some integer)."""
    if isinstance(to, CFloat) and isinstance(frm, (CInt, CFloat)):
        return _to_fp(x, fp_sort_c(to))
    if isinstance(frm, CFloat) and isinstance(to, CInt):
        b = c_bits(to)
        return z3.BV2Int(z3.fpToSBV(z3.RTZ(), x, z3.BitVecSort(b)) if to.signed
                         else z3.fpToUBV(z3.RTZ(), x, z3.BitVecSort(b)), is_signed=to.signed)
    if not (isinstance(frm, CInt) and isinstance(to, CInt)) or frm == to:
        return x
    lo, hi = c_bounds(to)
    flo, fhi = c_bounds(frm)
    if lo <= flo and fhi <= hi:
        return x
    if to.boolean:
        return z3.If(x != 0, 1, 0)
    lo, hi = c_bounds(to)
    m = 1 << c_bits(to)
    r = x % m
    return z3.If(r > hi, r - m, r) if to.signed else r


def c_div(a, b):
    """C's `/` on integers: truncation toward zero (z3's `/` is Euclidean)."""
    q = z3.If(a >= 0, a, -a) / z3.If(b >= 0, b, -b)
    return z3.If((a >= 0) == (b >= 0), q, -q)


def c_mod(a, b):
    """C's `%`: a - b * (a / b), the sign of the dividend."""
    return a - b * c_div(a, b)


_OPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
        ast.FloorDiv: c_div, ast.Div: c_div, ast.Mod: c_mod}
_CMP = {ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b,
        ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b}


_BV = 256                     # wide enough for every C and Rust integer, and their shifts
_BITOPS = {ast.BitAnd: lambda a, b: a & b, ast.BitOr: lambda a, b: a | b, ast.BitXor: lambda a, b: a ^ b,
           ast.LShift: lambda a, b: a << b, ast.RShift: lambda a, b: a >> b}   # >> arithmetic, like C on signed


def _to_bv(e):
    return z3.Int2BV(e, _BV)


def _from_bv(e):
    return z3.BV2Int(e, is_signed=True)


def _parenthesised(py: str, node) -> bool:
    """Whether `node` is written inside its own parentheses in `py`."""
    i, j = node.col_offset - 1, node.end_col_offset
    while i >= 0 and py[i] == " ":
        i -= 1
    while j < len(py) and py[j] == " ":
        j += 1
    return i >= 0 and py[i] == "(" and j < len(py) and py[j] == ")"


def _try_parse(py: str, text: str):
    try:
        return ast.parse(py.strip(), mode="eval")
    except SyntaxError:
        return ast.parse("0", mode="eval")      # the real parse below reports the error


def _ternary_to_python(s: str) -> str:
    """C's `c ? a : b` (right-associative, lowest precedence but assignment) as Python's
    `(a) if (c) else (b)`, also inside parentheses."""
    def top(s, ch, start=0):
        depth = 0
        for i in range(start, len(s)):
            c = s[i]
            if c in "([":
                depth += 1
            elif c in ")]":
                depth -= 1
            elif c == ch and depth == 0 and not (ch == ":" and (s[i + 1:i + 2] == ":" or s[i - 1:i] == ":")):
                return i
        return -1

    def inner(s):                               # rewrite inside every parenthesised group
        out, i = "", 0
        while i < len(s):
            if s[i] == "(":
                depth, j = 0, i
                while j < len(s):
                    depth += s[j] == "("
                    depth -= s[j] == ")"
                    if depth == 0:
                        break
                    j += 1
                out += "(" + rw(s[i + 1:j]) + ")"
                i = j + 1
            else:
                out += s[i]
                i += 1
        return out

    def rw(s):
        q = top(s, "?")
        if q < 0:
            return inner(s)
        depth_q, j = 0, q + 1                   # the `:` that matches this `?`
        while j < len(s):
            k_q, k_c = top(s, "?", j), top(s, ":", j)
            if k_c < 0:
                raise MTypeError(f"`?` without `:` in relation `{s}`")
            if 0 <= k_q < k_c:
                depth_q += 1
                j = k_q + 1
                continue
            if depth_q:
                depth_q -= 1
                j = k_c + 1
                continue
            j = k_c
            break
        return f"(({rw(s[q + 1:j])}) if ({rw(s[:q])}) else ({rw(s[j + 1:])}))"

    return rw(s)


def _as_int(e):
    return z3.If(e, 1, 0) if z3.is_bool(e) else e


def _as_bool(e):
    if z3.is_fp(e):
        return z3.Not(z3.fpIsZero(e))           # C: a float is true unless ±0 (NaN is true)
    return e if z3.is_bool(e) else e != 0


# C integer types a relation may cast to: (bits, signed)
CAST_INT = {"char": (8, True), "signed char": (8, True), "unsigned char": (8, False), "int8_t": (8, True),
            "uint8_t": (8, False), "short": (16, True), "unsigned short": (16, False), "int16_t": (16, True),
            "uint16_t": (16, False), "int": (32, True), "signed": (32, True), "unsigned": (32, False),
            "unsigned int": (32, False), "int32_t": (32, True), "uint32_t": (32, False), "long": (64, True),
            "long long": (64, True), "unsigned long": (64, False), "unsigned long long": (64, False),
            "int64_t": (64, True), "uint64_t": (64, False), "size_t": (64, False), "ssize_t": (64, True),
            "ptrdiff_t": (64, True), "intptr_t": (64, True), "uintptr_t": (64, False), "bool": (1, False),
            "_Bool": (1, False)}
TYPE_WORDS = {"unsigned", "signed", "char", "short", "int", "long", "float", "double", "_Bool", "bool",
              "void", "const", "struct"}

_CAST = re.compile(r"\(\s*((?:[A-Za-z_]\w*\s+)*[A-Za-z_]\w*)\s*((?:\*\s*)*)\)\s*(?=[\w(!-])")


def _casts_out(text: str, casts: list) -> str:
    """C casts `(T) e` (the relation syntax, relations.py) written as `__castK__ ** e`:
    Python's `**` binds like a C cast (tighter than `*` and unary `-` on its left, looser than
    postfix on its right), and K indexes `casts`, the C type of each."""

    def one(m):
        words = m.group(1).split()
        if words[0] in ("struct", "const") and len(words) >= 2 or all(w in TYPE_WORDS or w.endswith("_t") for w in words):
            casts.append((" ".join(w for w in words if w != "const"), bool(m.group(2).strip())))
            return f" __cast{len(casts) - 1}__ ** "
        return m.group(0)
    return _CAST.sub(one, text)


def _cast(cast: tuple, v, text: str):
    """The value of `(T) v` in C: to a pointer type, the same value; to an integer type, wrapped to
    T's range (to bool, `!= 0`); to a float type, rounded to it."""
    ty, ptr = cast
    if ptr:
        return v
    if ty in ("float", "double", "long double"):
        srt = {"float": z3.Float32(), "double": z3.Float64(), "long double": z3.FPSort(15, 64)}[ty]
        return _to_fp(v, srt)
    if ty not in CAST_INT:
        raise MTypeError(f"relation `{text}`: a cast to {ty} (only C integer, float and pointer types)")
    bits, signed = CAST_INT[ty]
    if z3.is_fp(v):                              # C: float -> integer truncates toward zero
        r = z3.fpToReal(v)
        v = z3.If(r >= 0, z3.ToInt(r), -z3.ToInt(-r))
    x = _as_int(v)
    if bits == 1:
        return z3.If(x != 0, 1, 0)
    m = 2 ** bits
    w = x % m
    return z3.If(w >= m // 2, w - m, w) if signed else w


def _top(s: str):
    """Positions in s at parenthesis depth 0 (brackets count too)."""
    depth = 0
    for i, ch in enumerate(s):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif depth == 0:
            yield i


def _logic_ops(s: str) -> str:
    """`=>` and `<=>` (the relation grammar; relations.py parses them too) as C operators the type
    layer reads: A => B is `!(A) || (B)` (right-associative), A <=> B is `!(A) == !(B)` (left-
    associative); both bind looser than `||` and tighter than `? :`, as in relations.py."""
    top = list(_top(s))
    q = next((i for i in top if s[i] == "?"), None)
    if q is not None:                                   # c ? a : b — the loosest: split it first
        depth_q, j = 0, None
        for i in top:
            if i > q and s[i] == "?":
                depth_q += 1
            elif i > q and s[i] == ":":
                if depth_q == 0:
                    j = i
                    break
                depth_q -= 1
        if j is not None:
            return f"({_logic_ops(s[:q])}) ? ({_logic_ops(s[q + 1:j])}) : ({_logic_ops(s[j + 1:])})"
    iffs = [i for i in top if s.startswith("<=>", i)]
    if iffs:
        parts, start = [], 0
        for i in iffs:
            parts.append(s[start:i])
            start = i + 3
        parts.append(s[start:])
        out = _logic_ops(parts[0])
        for p in parts[1:]:
            out = f"(!({out}) == !({_logic_ops(p)}))"
        return out
    imp = next((i for i in top if s.startswith("=>", i) and (i == 0 or s[i - 1] not in "<=>!")), None)
    if imp is not None:
        return f"(!({_logic_ops(s[:imp])}) || ({_logic_ops(s[imp + 2:])}))"
    out, i = [], 0                                      # no operator here: look inside each group
    while i < len(s):
        if s[i] == "(":
            depth, j = 0, i
            while j < len(s):
                depth += {"(": 1, ")": -1}.get(s[j], 0)
                if depth == 0:
                    break
                j += 1
            out.append("(" + _logic_ops(s[i + 1:j]) + ")")
            i = j + 1
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def relation_formula(text: str, env: dict):
    """ψ as a z3 Bool; `env` maps names (`p.x`, `flag'`) to z3 terms."""
    # every C name becomes V_<name> (a primed one V_<name>__prime), so names such as `in` parse
    def mangle(m):
        word, prime = m.group(1), m.group(2)
        if word in ("true", "false"):
            return word.capitalize()
        return "V_" + word + ("__prime" if prime else "")
    src = _logic_ops(text) if "=>" in text else text   # what is parsed; messages quote `text`, as written
    casts: list = []
    text_c = _casts_out(src, casts) if "**" not in src else src
    py = re.sub(r"(?<![\w.])([A-Za-z_]\w*)(')?", mangle, text_c)
    py = re.sub(r"\.([A-Za-z_]\w*)(')?", lambda m: ".F_" + m.group(1) + ("__prime" if m.group(2) else ""), py)
    py = py.replace("&&", " and ").replace("||", " or ")
    # C's unary `!` and `~` bind tighter than `==` and `+`; Python's `not` does not. So `~` is
    # written as unary `+` (read back as bitwise not) and `!` as `~` (read back as logical not); a
    # unary `+` in the relation itself is rejected first so the two cannot be confused.
    if any(isinstance(n, ast.UAdd) for n in ast.walk(_try_parse(re.sub(r"!(?!=)", "~", py.replace("~", "-")), text))):
        raise MTypeError(f"cannot parse relation `{text}`: unary `+` is not supported")
    py = py.replace("~", "+")
    py = re.sub(r"!(?!=)", "~", py)
    py = _ternary_to_python(" ".join(py.split()))
    try:
        tree = ast.parse(py.strip(), mode="eval").body
    except SyntaxError as e:
        # Python's own hints ("Perhaps you forgot a comma?") are about Python, not the relation syntax
        msg = re.sub(r"\.\s*Perhaps you forgot a comma\?", "", e.msg or "invalid syntax")
        raise MTypeError(f"cannot parse relation `{text}`: {msg} (function and method calls, `*p'`, "
                         f"Rust-side indexing, quantifiers and prose are not in the relation syntax)")

    def unmangle(s: str) -> str:
        s = s[2:]
        return s[: -len("__prime")] + "'" if s.endswith("__prime") else s

    def name_of(n):
        if isinstance(n, ast.Name):
            return unmangle(n.id)
        if isinstance(n, ast.Attribute):
            return f"{name_of(n.value)}.{unmangle(n.attr)}"
        raise MTypeError(f"unsupported term in relation `{text}`")

    def go(n):
        if isinstance(n, (ast.Name, ast.Attribute)):
            k = name_of(n)
            if k not in env and k in ("NAN", "INFINITY", "HUGE_VAL"):
                return z3.fpNaN(z3.Float64()) if k == "NAN" else z3.fpPlusInfinity(z3.Float64())
            if k not in env:
                raise MTypeError(f"relation `{text}` mentions unknown `{k}` (known: {', '.join(sorted(env))})")
            return env[k]
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, bool)):
            return z3.BoolVal(n.value) if isinstance(n.value, bool) else z3.IntVal(n.value)
        if isinstance(n, ast.Constant) and isinstance(n.value, float):
            return z3.FPVal(n.value, z3.Float64())    # a C double literal
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and len(n.args) == 1 \
                and unmangle(n.func.id) in ("isnan", "isinf", "isfinite", "signbit", "fabs"):
            fname, v = unmangle(n.func.id), go(n.args[0])
            v = v if z3.is_fp(v) else _to_fp(v, z3.Float64())
            return {"isnan": z3.fpIsNaN, "isinf": z3.fpIsInf, "signbit": z3.fpIsNegative,
                    "isfinite": lambda e: z3.Not(z3.Or(z3.fpIsNaN(e), z3.fpIsInf(e))),
                    "fabs": z3.fpAbs}[fname](v)
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Pow) and isinstance(n.left, ast.Name) \
                and n.left.id.startswith("V___cast"):
            return _cast(casts[int(n.left.id[len("V___cast"):].rstrip("_"))], go(n.right), text)
        if isinstance(n, ast.BoolOp):
            args = [_as_bool(go(v)) for v in n.values]
            return z3.And(*args) if isinstance(n.op, ast.And) else z3.Or(*args)
        if isinstance(n, ast.UnaryOp):
            v = go(n.operand)
            if isinstance(n.op, (ast.Not, ast.Invert)):
                return z3.Not(_as_bool(v))
            if isinstance(n.op, ast.UAdd):           # C's `~` (see above)
                return _from_bv(~_to_bv(_as_int(v)))
            if isinstance(n.op, ast.USub):
                return z3.fpNeg(v) if z3.is_fp(v) else -_as_int(v)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            la, lb = go(n.left), go(n.right)
            if z3.is_fp(la) or z3.is_fp(lb):
                srt = _wider(*[e.sort() for e in (la, lb) if z3.is_fp(e)])
                fa, fb = _to_fp(la, srt), _to_fp(lb, srt)
                if isinstance(n.op, ast.Mod):
                    raise MTypeError(f"relation `{text}`: `%` on floats is not C (use fmod in the code)")
                # IEEE arithmetic, rounding to nearest even; x / 0.0 is ±∞ or NaN (defined in IEEE)
                return {ast.Add: z3.fpAdd, ast.Sub: z3.fpSub, ast.Mult: z3.fpMul,
                        ast.Div: z3.fpDiv, ast.FloorDiv: z3.fpDiv}[type(n.op)](RNE, fa, fb)
            a, b = _as_int(la), _as_int(lb)
            if isinstance(n.op, (ast.Div, ast.FloorDiv, ast.Mod)):
                divisors.append(b)               # C: undefined for 0 — the relation then does not hold
            return _OPS[type(n.op)](a, b)
        if isinstance(n, ast.Compare):
            # C's precedence, not Python's chaining: < <= > >= bind tighter than == !=, and each
            # group is left-associative (`a == b < c` is `a == (b < c)`, `a < b < c` is `(a < b) < c`)
            for operand in [n.left] + n.comparators:
                if (isinstance(operand, ast.BinOp) and isinstance(operand.op, (ast.BitAnd, ast.BitOr, ast.BitXor))
                        and not _parenthesised(py, operand)):
                    raise MTypeError(f"relation `{text}`: parenthesise the bitwise operator next to a comparison "
                                     f"(in C `==` binds tighter than `&`, `|`, `^`)")
            terms, ops = [go(n.left)], list(n.ops)
            terms += [go(c) for c in n.comparators]

            def fold(ts, os):
                left = ts[0]
                for op, right in zip(os, ts[1:]):
                    if z3.is_fp(left) or z3.is_fp(right):
                        # IEEE comparisons: NaN is unequal to everything (itself too), +0 == -0
                        srt = _wider(*[e.sort() for e in (left, right) if z3.is_fp(e)])
                        l_, r_ = _to_fp(left, srt), _to_fp(right, srt)
                        left = {ast.Eq: z3.fpEQ, ast.NotEq: lambda p, q: z3.Not(z3.fpEQ(p, q)),
                                ast.Lt: z3.fpLT, ast.LtE: z3.fpLEQ, ast.Gt: z3.fpGT,
                                ast.GtE: z3.fpGEQ}[type(op)](l_, r_)
                        continue
                    if z3.is_bool(left) != z3.is_bool(right) or len(os) > 1:
                        left, right = _as_int(left), _as_int(right)
                    left = _CMP[type(op)](left, right)
                return left
            eq_ops = [i for i, op in enumerate(ops) if isinstance(op, (ast.Eq, ast.NotEq))]
            if not eq_ops or len(eq_ops) == len(ops):
                return fold(terms, ops)
            groups, gops, start = [], [], 0          # relational runs between equality operators
            for i in eq_ops + [len(ops)]:
                groups.append(fold(terms[start:i + 1], ops[start:i]))
                if i < len(ops):
                    gops.append(ops[i])
                start = i + 1
            return fold(groups, gops)
        if isinstance(n, ast.IfExp):
            a, b = go(n.body), go(n.orelse)
            if z3.is_bool(a) != z3.is_bool(b):
                a, b = _as_int(a), _as_int(b)
            return z3.If(_as_bool(go(n.test)), a, b)
        if isinstance(n, ast.BinOp) and type(n.op) in _BITOPS:
            a, b = _as_int(go(n.left)), _as_int(go(n.right))
            return _from_bv(_BITOPS[type(n.op)](_to_bv(a), _to_bv(b)))
        raise MTypeError(f"unsupported construct in relation `{text}`")

    divisors: list = []
    body = _as_bool(go(tree))
    return z3.And(*[d != 0 for d in divisors], body) if divisors else body


class Side:
    """The z3 view of one migration type over given source/target variables.

    `xs`: z3 terms for the source leaves (in `src_leaves` order); `ys`: one z3 Int per target
    component; `bounds`: per component (lo, hi) z3 terms (symbolic during checking, concrete for
    counterexamples) or None for opaque components."""

    def __init__(self, mt: MigType, xs: list, ys: list, bounds: list):
        self.mt, self.xs, self.ys, self.bounds = mt, xs, ys, bounds

    def holds(self):
        """In_T(x) ∧ In_T′(x′) ∧ ψ(x, x′)."""
        parts = []
        leaves = [lt for n, t in self.mt.src for _, lt in src_leaves(n, t)]
        parts += [in_c(x, lt) for x, lt in zip(self.xs, leaves)]
        for y, b in zip(self.ys, self.bounds):
            if b is not None:
                parts += [b[0] <= y, y <= b[1]]
        if self.mt.identity:
            comp, ctype = self.mt.tgt[0][1], self.mt.src[0][1]
            if comp.float and z3.is_fp(self.ys[0]):
                # identity on floats: the Rust value is the C value, exactly (rounding back gives it
                # again; NaN, ±∞ and ±0 included — `==` here is IEEE identity, not IEEE equality)
                y, x = self.ys[0], self.xs[0]
                if z3.is_fp(x):
                    parts += [y == _to_fp(x, y.sort()), _to_fp(y, x.sort()) == x]
                else:
                    parts += [y == _to_fp(x, y.sort()), z3.fpIsNormal(y) | z3.fpIsZero(y) | z3.fpIsSubnormal(y),
                              z3.fpToReal(y) == z3.ToReal(x)]
            elif comp.scalar and _bytes(ctype, comp):
                # C `char` data are bytes (signedness is implementation-defined): an 8-bit Rust
                # integer holds the same byte, `c as u8`
                lo, hi = comp.bounds
                parts.append(self.ys[0] == z3.If(self.xs[0] < lo, self.xs[0] + 256,
                                                 z3.If(self.xs[0] > hi, self.xs[0] - 256, self.xs[0])))
            elif comp.scalar:
                parts.append(self.ys[0] == self.xs[0])
        else:
            env = {}
            names = [ln for n, t in self.mt.src for ln, _ in src_leaves(n, t)]
            env.update(zip(names, self.xs))
            for (n, _), y in zip(self.mt.tgt, self.ys):
                env[_primed(n)] = y              # a Rust component is always `n'`, and `n` too
                env.setdefault(n, y)             # unless that is a C name (then `n` is the C value)
            if names == ["ret"] and len(self.ys) == 1:
                # a result may also be called `result` / `result'` (as in the relation syntax)
                env.setdefault("result", self.xs[0])
                env.setdefault("result'", self.ys[0])
            parts.append(relation_formula(self.mt.rel, env))
        return z3.And(*parts) if parts else z3.BoolVal(True)


def _primed(n: str) -> str:
    return n if n.endswith("'") else n + "'"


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


def opaque_coerces(have: str, want: str) -> bool:
    """Whether a value of opaque Rust type `have` can be passed where `want` is expected: the same
    type, or `&mut T` where `&T` is expected (Rust reborrows)."""
    norm = lambda t: re.sub(r"\s+", " ", re.sub(r"'\w+\s*", "", t).strip())   # lifetimes do not matter
    have, want = norm(have), norm(want)
    return have == want or (have.startswith("&mut ") and want == "&" + have[len("&mut "):])


def shape_mismatch(a: MigType, b: MigType) -> str | None:
    """Why ⟦a⟧ and ⟦b⟧ cannot be compared component-wise (None if they can)."""
    if a.structural or b.structural:
        if not (a.structural and b.structural):
            return f"target types {a.tgt_text or a.tgt[0][1].text} and {b.tgt_text or b.tgt[0][1].text} are incompatible"
        return compat(a.tree, b.tree).reason
    sa = [t for _, t in a.src]
    sb = [t for _, t in b.src]
    if len(sa) != len(sb):
        return f"{len(sa)} source values vs {len(sb)}"
    for x, y in zip(sa, sb):
        if x != y and not (isinstance(x, (CInt, CFloat)) and isinstance(y, (CInt, CFloat))) \
                and not (isinstance(x, CPtr) and isinstance(y, CPtr)):
            return f"source types {x} and {y} differ"
    if len(a.tgt) != len(b.tgt):
        return f"{len(a.tgt)} target components vs {len(b.tgt)}"
    for (_, x), (_, y) in zip(a.tgt, b.tgt):
        if x.float or y.float:
            why = float_mismatch(a.src[0][1] if len(a.src) == 1 else None, x,
                                 b.src[0][1] if len(b.src) == 1 else None, y)
            if why:
                return why
            continue
        if x.scalar != y.scalar or (not x.scalar and not opaque_coerces(x.text, y.text)):
            return f"target types {x.text} and {y.text} are incompatible"
    return None


def subtype_formula(a: MigType, b: MigType, bounds_a: list, bounds_b: list, tag: str):
    """τA <: τB as a closed z3 formula over the given (possibly symbolic) target bounds:
    ∀x, x′. ⟦τA⟧(x, x′) ⇒ ⟦τB⟧(conv(x), x′). The source value is converted by C's own rules when
    the two source integer types differ (a copy `long l = i;`)."""
    if shape_mismatch(a, b):
        return z3.BoolVal(False)
    if a.structural:
        return _structural_formula(a, b, bounds_a, bounds_b, tag)
    xs, xsb = [], []
    for (n, ta), (_, tb) in zip(a.src, b.src):
        for ln, lt in src_leaves(n, ta):
            v = _src_var(f"{tag}!c!{ln}", lt)
            xs.append(v)
            xsb.append(c_convert(v, lt, tb) if isinstance(tb, (CInt, CFloat)) else v)
    ys = [_tgt_var(f"{tag}!r!{n}", c) for n, c in a.tgt]
    lhs = Side(a, xs, ys, bounds_a).holds()
    rhs = Side(b, xsb, ys, bounds_b).holds()
    return z3.ForAll(xs + ys, z3.Implies(lhs, rhs)) if xs + ys else z3.Implies(lhs, rhs)


def concrete_bounds(mt: MigType) -> list:
    return [c.bounds for c in mt.bound_slots()]


def counterexample(a: MigType, b: MigType) -> dict | None:
    """A pair (x, x′) allowed by a but not by b, as {name: value}; None if a <: b."""
    if shape_mismatch(a, b):
        return None
    if a.structural:
        return _structural_counterexample(a, b)
    xs, xsb, names = [], [], []
    for (n, ta), (_, tb) in zip(a.src, b.src):
        for ln, lt in src_leaves(n, ta):
            v = _src_var(f"c!{ln}", lt)
            xs.append(v)
            names.append(ln)
            xsb.append(c_convert(v, lt, tb) if isinstance(tb, (CInt, CFloat)) else v)
    ys = [_tgt_var(f"r!{n}", c) for n, c in a.tgt]
    s = z3.Optimize()   # prefer small witnesses (x = -1 rather than x = -2^31)
    s.add(Side(a, xs, ys, concrete_bounds(a)).holds())
    s.add(z3.Not(Side(b, xsb, ys, concrete_bounds(b)).holds()))
    for v in xs + ys:
        if not z3.is_fp(v):
            s.minimize(z3.If(v >= 0, v, -v))
    if s.check() != z3.sat:
        return None
    m = s.model()
    out = {n: model_value(m, x) for n, x in zip(names, xs)}
    for (n, c), y in zip(a.tgt, ys):
        if (c.scalar or c.float) and not (a.identity and len(xs) == 1):
            out[n if n not in out else _primed(n)] = model_value(m, y)
    return out


def subtype_verdict(a: MigType, b: MigType, timeout_ms: int = 10000):
    """True / False / None (the solver could not decide: quantifiers, non-linear relations)."""
    if shape_mismatch(a, b):
        return False
    s = z3.Solver()
    s.set("timeout", timeout_ms)
    s.add(z3.Not(subtype_formula(a, b, concrete_bounds(a), concrete_bounds(b), "c")))
    r = s.check()
    return True if r == z3.unsat else False if r == z3.sat else None


def is_subtype(a: MigType, b: MigType) -> bool:
    """Whether a <: b is proved (undecided counts as not proved; use subtype_verdict to tell)."""
    return subtype_verdict(a, b) is True


# ------------------------------------------------------------------ Rust type trees (notes 02-04)


class TK(StrEnum):
    """The kind of a Rust type tree (`T.kind`). A StrEnum, so it prints and serialises as its value."""
    SCALAR = "scalar"
    REF = "ref"
    BOX = "box"
    RAW = "raw"
    RC = "rc"
    CELL = "cell"
    SLICE = "slice"
    VEC = "vec"
    ARRAY = "array"
    OPT = "opt"
    STR = "str"
    STRING = "string"
    NAMED = "named"
    TUPLE = "tuple"
    UNIT = "unit"
    FN = "fn"
    OTHER = "other"


@dataclass(frozen=True)
class T:
    """A Rust type tree. kind: a `TK` (scalar | ref | box | raw | rc | cell | slice | vec | array | opt |
    str | string | named | tuple | unit | fn | other). `inner` for the one-argument constructors and a fn's result,
    `mut` for ref/raw, `name` for named/scalar/other (its spelling), `items` for tuples and a fn's
    parameters."""
    kind: str
    inner: "T | None" = None
    mut: bool = False
    name: str = ""
    items: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "kind", TK(self.kind))    # an unknown kind fails here, not silently later

    def __str__(self):
        k = self.kind
        if k in (TK.SCALAR, TK.NAMED, TK.OTHER):
            return self.name
        if k == TK.REF:
            return f"&{'mut ' if self.mut else ''}{self.inner}"
        if k == TK.RAW:
            if self.name == "NonNull":
                return f"NonNull<{self.inner}>"
            return f"*{'mut' if self.mut else 'const'} {self.inner}"
        if k == TK.BOX:
            return f"Box<{self.inner}>"
        if k == TK.RC:
            return f"{self.name or 'Rc'}<{self.inner}>"
        if k == TK.CELL:
            return f"{self.name or 'RefCell'}<{self.inner}>"
        if k == TK.VEC:
            return f"Vec<{self.inner}>"
        if k == TK.OPT:
            return f"Option<{self.inner}>"
        if k == TK.SLICE:
            return f"[{self.inner}]"
        if k == TK.ARRAY:
            return f"[{self.inner}; {self.name}]"
        if k == TK.STR:
            return "str"
        if k == TK.STRING:
            return "String"
        if k == TK.UNIT:
            return "()"
        if k == TK.FN:
            ret = "" if self.inner is None or self.inner.kind == TK.UNIT else f" -> {self.inner}"
            return f"{self.name + ' ' if self.name else ''}fn({', '.join(map(str, self.items))}){ret}"
        return "(" + ", ".join(map(str, self.items)) + ")"


@functools.lru_cache(maxsize=None)
def same_struct(mapped: str, named: str) -> bool:
    """Whether a Rust type name at a C struct position is the struct's mapping: the same name, or an
    instance of a generic mapping (`CbmtBuffer<CbmtNode>` of `CbmtBuffer<T>`)."""
    return mapped == named or mapped.split("<")[0].strip() == named.split("<")[0].strip()


def group_members(key: str) -> tuple | None:
    """The C parameters of a parameter-group key `"(data, length)"` of a proposal, or None if the key
    is a single parameter. The one place group keys are read."""
    key = key.strip()
    if not key.startswith("("):
        return None
    return tuple(m.strip() for m in key[1:-1].split(",") if m.strip())


def rust_struct_name(text: str) -> str:
    """The Rust name of a struct mapping as the types spell it: lifetime parameters dropped
    (`BitReader<'a>` -> `BitReader`, `Tree<'a, T>` -> `Tree<T>`), as `parse_rtype` drops them."""
    t = parse_rtype(text)
    return str(t) if t.kind == TK.NAMED else text.strip()


def parse_rtype(text: str) -> T:
    """Parse a Rust type (best effort: anything not understood is an opaque `other`)."""
    toks = re.findall(r"'\w+|::|->|[A-Za-z_]\w*|\d+|[&*\[\];(),<>]|\S", text)
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def take():
        t = peek()
        pos[0] += 1
        return t

    def ty() -> T:
        t = take()
        if t is None:
            return T(TK.OTHER, name=text.strip())
        if t == "&":
            if peek() and peek().startswith("'"):
                take()
            mut = peek() == "mut"
            if mut:
                take()
            return T(TK.REF, ty(), mut)
        if t == "*":
            q = take()
            return T(TK.RAW, ty(), q == "mut")
        if t == "[":
            inner = ty()
            if peek() == ";":
                take()
                n = take()
                take()  # ]
                return T(TK.ARRAY, inner, name=n)
            take()  # ]
            return T(TK.SLICE, inner)
        if t == "(":
            items = []
            while peek() not in (")", None):
                items.append(ty())
                if peek() == ",":
                    take()
            take()
            return T(TK.UNIT) if not items else T(TK.TUPLE, items=tuple(items))
        if t in ("unsafe", "extern") or (t == "fn" and peek() == "("):
            # a function pointer type: [unsafe] [extern "C"] fn(P1, P2, ...) [-> R]; the qualifiers
            # are part of the type (an `extern "C" fn` is not a `fn`)
            quals = []
            while t in ("unsafe", "extern"):
                quals.append(t)
                if t == "extern" and peek() == '"':
                    take()                                   # the ABI string `"C"`
                    abi = []
                    while peek() not in ('"', None):
                        abi.append(take())
                    take()
                    quals.append('"' + "".join(abi) + '"')
                t = take()
            if t != "fn" or take() != "(":
                return T(TK.OTHER, name=text.strip())
            params = []
            while peek() not in (")", None):
                if re.fullmatch(r"[A-Za-z_]\w*", peek() or "") and pos[0] + 1 < len(toks) and toks[pos[0] + 1] == ":" \
                        and (pos[0] + 2 >= len(toks) or toks[pos[0] + 2] != ":"):
                    take(), take()                           # a named parameter `x: T`
                params.append(ty())
                if peek() == ",":
                    take()
            take()
            ret = T(TK.UNIT)
            if peek() == "->":
                take()
                ret = ty()
            return T(TK.FN, ret, name=" ".join(quals), items=tuple(params))
        if t in ("impl", "dyn", "fn"):
            depth, start = 0, pos[0] - 1
            while peek() is not None and not (depth == 0 and peek() in (",", ">", ")")):
                c = take()
                depth += c in "(<[" and 1 or 0
                depth -= c in ")>]" and 1 or 0
            return T(TK.OTHER, name=" ".join(toks[start:pos[0]]))
        # a path with optional generic arguments
        name = t
        while peek() == "::":
            take()
            name = take() or name
        args = []
        if peek() == "<":
            take()
            while peek() not in (">", None):
                if peek().startswith("'"):
                    take()
                else:
                    args.append(ty())
                if peek() == ",":
                    take()
            take()
        if (name in _RINTS or name in ("bool", "char")) and not args:
            return T(TK.SCALAR, name=name)
        if name == "Box" and len(args) == 1:
            return T(TK.BOX, args[0])
        if name in ("Rc", "Arc") and len(args) == 1:
            return T(TK.RC, args[0], name=name)   # shared ownership of the pointee
        if name == "Weak" and len(args) == 1:
            return T(TK.RC, args[0], name="Weak")   # a non-owning Rc (upgrade() to use it)
        if name in ("RefCell", "Cell", "Mutex", "RwLock", "UnsafeCell") and len(args) == 1:
            return T(TK.CELL, args[0], name=name)  # interior mutability, transparent to the C value
        if name == "NonNull" and len(args) == 1:
            return T(TK.RAW, args[0], True, name="NonNull")
        if name == "Vec" and len(args) == 1:
            return T(TK.VEC, args[0])
        if name == "Option" and len(args) == 1:
            return T(TK.OPT, args[0])
        if name == "str":
            return T(TK.STR)
        if name == "String":
            return T(TK.STRING)
        spelled = name + ("<" + ", ".join(map(str, args)) + ">" if args else "")
        return T(TK.NAMED, name=spelled)

    try:
        out = ty()
    except Exception:
        return T(TK.OTHER, name=text.strip())
    return out if pos[0] >= len(toks) else T(TK.OTHER, name=text.strip())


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


def mutable(t: T) -> bool:
    """Whether a value of this type can be written through (`&mut`, owned values, raw `*mut`,
    `Rc<RefCell<T>>`)."""
    if t.kind == TK.OPT:
        return mutable(t.inner)
    if t.kind == TK.RC:
        return t.inner.kind == TK.CELL
    if t.kind == TK.REF:
        return t.mut
    if t.kind == TK.RAW:
        return t.mut
    return True


def nullable(t: T) -> bool:
    return t.kind == TK.OPT or (t.kind == TK.RAW and t.name != "NonNull")


@dataclass
class Compat:
    reason: str | None          # None: compatible
    pairs: list                 # [(leaf path in a, leaf path in b, invariant)]
    notes: list                 # local conversions the code needs ("Some(..)", "&*b", …)


def compat(a: T, b: T) -> Compat:
    """Memoised: see `_compat` (the result's lists are fresh copies, so callers may extend them)."""
    c = _compat_cached(a, b)
    return Compat(c.reason, list(c.pairs), list(c.notes))


@functools.lru_cache(maxsize=None)
def _compat_cached(a: T, b: T) -> Compat:
    return _compat(a, b)


def _is_dyn_any(t: T) -> bool:
    """`dyn Any` (`dyn std::any::Any`, with or without `+ Send` / `'static` bounds)."""
    if t.kind != TK.OTHER:
        return False
    words = re.findall(r"[A-Za-z_]\w*", t.name)
    return bool(words) and words[0] == "dyn" and "Any" in words and not ({"Fn", "FnMut", "FnOnce"} & set(words))


def _compat(a: T, b: T) -> Compat:
    """Structural subtyping of type trees (design-pointers.md): conflicts, paired scalar leaves
    and the local conversions used."""
    pairs, notes = [], []

    def go(x: T, y: T, px: tuple, py: tuple, inv: bool) -> str | None:
        kx, ky = x.kind, y.kind
        if ky == TK.OTHER and _is_dyn_any(y) and py and py[-1] in ("&", "box") and not _is_dyn_any(x) \
                and kx not in (TK.OTHER, TK.STR, TK.SLICE):
            # an unsized coercion: behind a pointer any sized 'static type is a `dyn Any`
            # (`Box<Dict>` as `Box<dyn Any>`, C's `void *` taking any object); other traits are not
            # checked, so only Any
            notes.append(f"unsized coercion: {x} → {y}")
            return None
        if kx == TK.SCALAR and ky == TK.SCALAR:
            if x.name != y.name and inv:
                # behind `&mut` the value is written back into the same memory: no conversion
                return f"{x} and {y} differ behind a mutable reference (it needs the same type)"
            if x.name != y.name and ("&" in px or "&" in py):
                # a borrowed slice / referent cannot be converted in place
                return f"{x} and {y} differ behind a reference (it needs the same type)"
            if x.name != y.name and (px or py):
                notes.append(f"convert the elements ({x} → {y}): a copy")
            pairs.append((px, py, inv))
            return None
        if kx == TK.OPT and ky == TK.OPT:
            return go(x.inner, y.inner, px + ("?",), py + ("?",), inv)
        if kx == TK.OPT and ky == TK.RAW and y.name != "NonNull":
            notes.append(f"into a raw pointer (None ↦ null): {x} → {y}")
            return go(x.inner, y, px + ("?",), py, inv)
        if kx == TK.OPT:
            return f"{x} may be None (NULL), but {y} cannot"
        if ky == TK.OPT:
            notes.append(f"Some(..): {x} → {y}")
            return go(x, y.inner, px, py + ("?",), inv)
        if kx == TK.REF and ky == TK.REF:
            if y.mut and not x.mut:
                return f"{x} is a shared reference, but {y} needs a mutable one"
            return deref(x.inner, y.inner, px + ("&",), py + ("&",), inv or y.mut)
        if kx == TK.RAW and ky == TK.RAW:
            if y.mut and not x.mut:
                return f"{x} is a const pointer, but {y} needs a mutable one"
            return go(x.inner, y.inner, px + ("ptr",), py + ("ptr",), inv or y.mut)
        if kx == TK.REF and ky == TK.RAW:
            if y.mut and not x.mut:
                return f"{x} is a shared reference, but {y} needs a mutable pointer"
            return go(x.inner, y.inner, px + ("&",), py + ("ptr",), inv or y.mut)
        if kx == TK.RAW and ky == TK.REF:
            if x.name != "NonNull":
                return f"{x} may be NULL, but {y} cannot"
            notes.append(f"unsafe dereference: {x} → {y}")
            return go(x.inner, y.inner, px + ("ptr",), py + ("&",), inv or y.mut)
        if kx == TK.CELL and ky == TK.CELL:
            if (x.name or "RefCell") != (y.name or "RefCell"):
                return f"{x} and {y} are different types"
            return go(x.inner, y.inner, px + ("cell",), py + ("cell",), True)
        if kx == TK.RC and ky == TK.RC:
            nx, ny = x.name or "Rc", y.name or "Rc"
            if nx != ny and {nx, ny} != {"Rc", "Weak"}:
                return f"{x} and {y} are different types"
            if x.name != y.name:
                notes.append(f"{'Rc::downgrade' if y.name == 'Weak' else 'upgrade()'}: {x} → {y}")
            return go(x.inner, y.inner, px + ("box",), py + ("box",), inv)
        if kx == TK.RC and ky == TK.REF:
            notes.append(f"borrow the shared value: {x} → {y}")
            inner = x.inner.inner if x.inner.kind == TK.CELL else x.inner
            return go(inner, y.inner, px + ("box",) + (("cell",) if x.inner.kind == TK.CELL else ()),
                      py + ("&",), inv or y.mut)
        if kx == TK.BOX and ky == TK.RC and y.name != "Weak":
            # an owned box moved into shared ownership (SlothLang `S->top = p`)
            notes.append(f"Rc::from(b) (moves the box): {x} → {y}")
            return go(x.inner, y.inner, px + ("box",), py + ("box",), inv)
        if kx == TK.REF and x.inner is not None and x.inner.kind == TK.RC and ky == TK.RC:
            # another owner of a shared value (worsp `obj = &memory_pool[i]` with Rc elements)
            notes.append(f"Rc::clone: {x} → {y}")
            return go(x.inner, y, px + ("&",), py, inv)
        if kx == TK.BOX and ky == TK.BOX:
            return go(x.inner, y.inner, px + ("box",), py + ("box",), inv)
        if kx == TK.BOX and ky == TK.REF:
            notes.append(f"borrow (&*b): {x} → {y}")
            return go(x.inner, y.inner, px + ("box",), py + ("&",), inv or y.mut)
        if kx == TK.VEC and ky == TK.VEC:
            return go(x.inner, y.inner, px + ("[]",), py + ("[]",), inv)
        if kx in (TK.VEC, TK.ARRAY) and ky == TK.REF and y.inner.kind == TK.SLICE:
            notes.append(f"borrow as a slice: {x} → {y}")
            return go(x.inner, y.inner.inner, px + ("[]",), py + ("&", "[]"), inv or y.mut)
        if kx == TK.SLICE and ky == TK.SLICE:
            return go(x.inner, y.inner, px + ("[]",), py + ("[]",), inv)
        if kx == TK.STR and ky == TK.STR:
            pairs.append((px + ("[]",), py + ("[]",), inv))
            return None
        if kx == TK.ARRAY and ky == TK.ARRAY:
            if x.name != y.name:
                return f"{x} and {y} have different lengths"
            return go(x.inner, y.inner, px + ("[]",), py + ("[]",), inv)
        if kx in (TK.STRING,) and ky == TK.STRING:
            pairs.append((px + ("[]",), py + ("[]",), inv))
            return None
        if kx == TK.REF and x.inner.kind == TK.STR and ky == TK.STRING:
            notes.append(f".to_string(): {x} → {y}")
            pairs.append((px + ("&", "[]"), py + ("[]",), inv))
            return None
        if kx == TK.STRING and ky == TK.REF and y.inner.kind == TK.STR:
            notes.append(f"borrow as &str: {x} → {y}")
            pairs.append((px + ("[]",), py + ("&", "[]"), inv))
            return None
        if kx == TK.ARRAY and ky == TK.REF and y.inner.kind not in (TK.ARRAY, TK.SLICE):
            # a C array where a pointer to one value is expected: it decays to its first element
            notes.append(f"its first element (&{'mut ' if y.mut else ''}x[0]): {x} → {y}")
            return go(x.inner, y.inner, px + ("[]",), py + ("&",), inv or y.mut)
        if ky == TK.REF and kx in (TK.NAMED, TK.VEC, TK.ARRAY, TK.STRING, TK.BOX, TK.RC, TK.TUPLE):
            # a value passed where a reference is expected: `&x` / `&mut x`
            notes.append(f"borrow (&{'mut ' if y.mut else ''}x): {x} → {y}")
            return go(x, y.inner, px, py + ("&",), inv or y.mut)
        if kx == TK.FN and ky == TK.FN:
            # Rust fn pointer types do not convert: the same parameters and result (lifetimes aside)
            return None if str(x) == str(y) else f"{x} and {y} are different function types"
        if kx == TK.NAMED and ky == TK.NAMED:
            return None if x.name == y.name else f"{x} and {y} are different types"
        if kx == TK.TUPLE and ky == TK.TUPLE and len(x.items) == len(y.items):
            return None if str(x) == str(y) else f"{x} and {y} are different types"
        if kx == ky and kx in (TK.UNIT,):
            return None
        if kx == TK.OTHER and ky == TK.OTHER and x.name.replace(" ", "") == y.name.replace(" ", ""):
            return None
        return f"{x} and {y} are incompatible"

    def deref(x: T, y: T, px: tuple, py: tuple, inv: bool) -> str | None:
        """Below a reference: the implicit deref coercions (`&Vec<T>` → `&[T]`, `&String` → `&str`,
        `&Box<T>` → `&T`, `&[T; N]` → `&[T]`) and `&str` → `&[u8]` (`.as_bytes()`)."""
        if x.kind in (TK.VEC, TK.ARRAY) and y.kind == TK.SLICE:
            return go(x.inner, y.inner, px + ("[]",), py + ("[]",), inv)
        if x.kind in (TK.SLICE, TK.VEC) and y.kind == TK.ARRAY:
            notes.append(f"try_into(): a slice as {y} (the length is checked at run time)")
            return go(x.inner, y.inner, px + ("[]",), py + ("[]",), inv)
        if x.kind == TK.STRING and y.kind == TK.STR:
            pairs.append((px + ("[]",), py + ("[]",), inv))
            return None
        if x.kind == TK.STR and y.kind == TK.SLICE and y.inner.kind == TK.SCALAR:
            notes.append(f".as_bytes(): &str → &{y}")
            pairs.append((px + ("[]",), py + ("[]",), inv))
            return None
        if x.kind == TK.BOX and y.kind != TK.BOX:
            return deref(x.inner, y, px + ("box",), py, inv)
        if x.kind == TK.STR and y.kind == TK.STR:
            pairs.append((px + ("[]",), py + ("[]",), inv))
            return None
        return go(x, y, px, py, inv)

    reason = go(a, b, (), (), False)
    return Compat(reason, pairs if reason is None else [], notes)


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


def leaf_label(path: tuple) -> str:
    """Words for a position in a type: () the value, ("&", "[]") its elements, ("&",) its
    referent, ("?", "box") its boxed value."""
    words = []
    for i, step in enumerate(path):
        if step == "[]":
            words.append("elements")
        elif step in ("&", "box", "ptr") and (i + 1 == len(path) or path[i + 1] not in ("[]",)):
            words.append({"&": "referent", "box": "boxed value", "ptr": "pointee"}[step])
    return " of the ".join(reversed(words)) if words else "value"


def _structural_counterexample(a: MigType, b: MigType) -> dict | None:
    for (_, la), (_, lb), inv in _leaf_pairs(a, b):
        la, lb = _same_storage(la, lb)
        ta, tb = _leaf_type(la, "v"), _leaf_type(lb, "v")
        for x, y in ((ta, tb), (tb, ta)) if inv else ((ta, tb),):
            cx = counterexample(x, y)
            if cx is not None:
                return {f"{leaf_label(la.path)} (as {x.tgt_text} → {y.tgt_text})": cx.get("v")}
    return None

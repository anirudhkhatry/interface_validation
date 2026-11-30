"""C as the source language: the data model, integer types and their values, C's conversions, and
relations written as C expressions (casts, C precedence, `?:`, `NAN`, truncating `/`)."""
from __future__ import annotations

import ast
import re

import z3

from ...types import CFloat, CInt, CStruct, Type, leaf_paths
from ..core import MTypeError, RNE, _as_bool, _as_int, _to_fp, _wider


# The target's data model: "lp64" (default; 64-bit Linux/macOS) or "ilp32" (32-bit). It sets C's
# data-model-dependent integers (long, size_t, ptrdiff_t: CInt.model == "long") and Rust's
# usize/isize together, so size_t ↦ usize stays an identity on either target. Set it before
# lowering (`set_target`); `python3 -m semadapt.mtypes.c_to_rust ... --target ilp32`.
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


def fp_sort_c(t):
    return {32: z3.Float32(), 64: z3.Float64(), 80: z3.FPSort(15, 64), 128: z3.Float128()}[t.bits]


def _src_var(name: str, t):
    return z3.FP(name, fp_sort_c(t)) if isinstance(t, CFloat) else z3.Int(name)


def c_bounds(t: Type) -> tuple[int, int] | None:
    if isinstance(t, CInt):
        b = c_bits(t)
        return (-(1 << (b - 1)), (1 << (b - 1)) - 1) if t.signed else (0, (1 << b) - 1)
    return None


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

"""Transport a call recorded on the C program P into a Rust test of the interface.

The test calls the Rust function with the recorded C inputs mapped through the migration types, and
asserts that the result and every `&mut` post-state equal P's, mapped the same way: the oracle is
P's own behaviour (paper, stage 2: "the expected target outputs are derived mechanically from the
source program through the migration types"). Value mapping, per shape (record.py) and Rust type:

  scalar          integer literal of the Rust type; a C char as a u8 / i8 byte (-1 is 255u8); a
                  C int as bool (`!= 0`); floats as f64 / f32 literals
  str             &str "..." (valid UTF-8 only) / String::from(..) / c"..." for &CStr /
                  a byte slice &[..] / vec![..]
  slice           &[..][..], &mut binding[..], vec![..], &mut binding (a Vec), [..; N]
  deref           &v, &mut binding, Box::new(v)
  struct          Name { field: v, ... } over the mapped fields
  opt             None for NULL, Some(v) otherwise

A call whose values cannot be expressed in its Rust types (a C value outside the Rust type's range,
non-UTF-8 bytes for a &str, NaN, a truncated recursive value) is not transported:
`Untransportable` says why, and the call is reported, never approximated.
"""
from __future__ import annotations

import re

from ..mtypes.c_to_rust.rtypes import parse_rtype
from ..mtypes.c_to_rust.report import _ident
from ..types import CFloat, CInt
from .record import Shape

_RANGES = {f"{s}{b}": ((-(1 << (b - 1)), (1 << (b - 1)) - 1) if s == "i" else (0, (1 << b) - 1))
           for s in "iu" for b in (8, 16, 32, 64, 128)}
_RANGES.update({"usize": (0, (1 << 64) - 1), "isize": (-(1 << 63), (1 << 63) - 1)})
_ALIASES = {"c_char": "i8", "c_schar": "i8", "c_uchar": "u8", "c_short": "i16", "c_ushort": "u16", "c_int": "i32",
            "c_uint": "u32", "c_long": "i64", "c_ulong": "u64", "c_longlong": "i64", "c_ulonglong": "u64",
            "c_float": "f32", "c_double": "f64", "size_t": "usize"}


class Untransportable(Exception):
    pass


def rust_str(text: str) -> str:
    """A Rust string literal for `text` (Rust escapes: \\u{..}, not JSON's \\uXXXX)."""
    out = []
    for ch in text:
        if ch in '"\\':
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{{{ord(ch):x}}}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _strip_opt(t):
    return t.inner if t.kind == "opt" else t


class Lit:
    """Rust expressions for recorded values; `setup` collects `let` bindings a call needs."""

    def __init__(self, prefix: str, compare: bool = False):
        # compare: an expected value for assert_eq! — references as shared references, no bindings
        self.prefix, self.setup, self.n, self.compare = prefix, [], 0, compare

    def binding(self, expr: str) -> str:
        self.n += 1
        name = f"{self.prefix}{self.n}"
        self.setup.append(f"let mut {name} = {expr};")
        return name

    # -- values (owned, by value)
    def value(self, s: Shape, rust: str, v) -> str:
        t = parse_rtype(rust)
        if isinstance(v, dict) and v.get("trunc"):
            raise Untransportable("a recursive value deeper than the recorder follows")
        if t.kind == "opt" or s.kind == "opt":
            if isinstance(v, dict) and v.get("null"):
                if t.kind != "opt":
                    raise Untransportable(f"NULL where {rust} cannot be None")
                return "None"
            inner_s = s.inner if s.kind == "opt" else s
            return f"Some({self.value(inner_s, str(t.inner) if t.kind == 'opt' else rust, v)})"
        if isinstance(v, dict) and v.get("null"):
            raise Untransportable(f"NULL where {rust} is expected")
        if s.kind == "scalar":
            return self.scalar(s, t, v)
        if s.kind == "str":
            return self.string(t, rust, v)
        if s.kind == "slice":
            return self.seq(s, t, rust, v)
        if s.kind == "deref":
            if t.kind == "box":
                return f"Box::new({self.value(s.inner, str(t.inner), v)})"
            if t.kind == "ref":
                if t.mut and not self.compare:
                    return f"&mut {self.binding(self.value(s.inner, str(t.inner), v))}"
                return f"&{self.value(s.inner, str(t.inner), v)}"
            return self.value(s.inner, rust, v)
        if s.kind == "struct":
            if t.kind in ("box",):
                return f"Box::new({self.value(s, str(t.inner), v)})"
            if t.kind == "ref":
                inner = self.value(s, str(t.inner), v)
                return f"&mut {self.binding(inner)}" if t.mut and not self.compare else f"&{inner}"
            if not isinstance(v, dict):
                raise Untransportable(f"struct value expected for {rust}")
            parts = [f"{_ident(rf)}: {self.value(fs, fs.rust, v.get(cf))}" for cf, rf, fs in s.fields]
            if s.generic:
                parts.append("_p: core::marker::PhantomData")
            return f"{s.rust_name} {{ {', '.join(parts)} }}"
        raise Untransportable(f"shape {s.kind}")

    def scalar(self, s: Shape, t, v) -> str:
        name = _ALIASES.get(t.name.split("::")[-1], t.name) if t.kind in ("scalar", "named") else ""
        if isinstance(v, str):                                    # "nan", "inf"
            raise Untransportable(f"{v} cannot be compared with assert_eq")
        if name in ("f32", "f64"):
            x = repr(float(v))
            return f"{x}{name}" if "e" not in x and "inf" not in x else f"({x} as {name})"
        if s.boolean or name == "bool":
            return "true" if v else "false"
        if name == "char":
            # a C char is a byte: -1 is U+00FF; a wider C integer is the code point itself
            cp = int(v) & 0xFF if isinstance(s.ctype, CInt) and s.ctype.bits == 8 else int(v)
            if not (0 <= cp <= 0x10FFFF) or 0xD800 <= cp <= 0xDFFF:
                raise Untransportable(f"{v} is not a char")
            return f"'\\u{{{cp:x}}}'"
        if name not in _RANGES:
            raise Untransportable(f"{t} is not a scalar Rust type")
        x = int(v)
        if s.byte:                                                 # the same byte, other signedness
            x = x & 0xFF if name == "u8" else (x & 0xFF) - 256 if (x & 0xFF) > 127 else x & 0xFF
        lo, hi = _RANGES[name]
        if not lo <= x <= hi:
            raise Untransportable(f"the C value {x} is outside {name}")
        return f"{x}{name}" if x >= 0 else f"({x}{name})"

    def string(self, t, rust: str, v) -> str:
        if not isinstance(v, list):
            raise Untransportable("string bytes expected")
        base = t
        while base.kind in ("ref", "box") and base.inner is not None:
            base = base.inner
        if base.kind in ("str", "string") or "CStr" in rust or "CString" in rust:
            try:
                text = bytes(x & 0xFF for x in v).decode("utf-8")
            except UnicodeDecodeError:
                raise Untransportable("bytes that are not UTF-8 for a Rust string")
            lit = rust_str(text)
            if "CString" in rust:
                return f"std::ffi::CString::new({lit}).unwrap()"
            if "CStr" in rust:
                return f"c{lit}"
            if base.kind == "string":
                return f"String::from({lit})"
            return lit
        if base.kind in ("slice", "vec", "array"):
            el = base.inner.name if base.inner is not None else "u8"
            vals = ", ".join(self.scalar(Shape("scalar", CInt(8, True), el, byte=True), parse_rtype(el), x) for x in v)
            if base.kind == "vec":
                expr = f"vec![{vals}]"
                if t.kind == "ref":
                    return f"&mut {self.binding(expr)}" if t.mut and not self.compare else f"&{expr}"
                return expr
            arr = f"[{vals}]" if v else f"[0{el}; 0]"
            if t.kind == "ref":
                return f"&mut {self.binding(arr)}[..]" if t.mut and not self.compare else f"&{arr}[..]"
            return arr
        raise Untransportable(f"a C string for {rust}")

    def seq(self, s: Shape, t, rust: str, v) -> str:
        if not isinstance(v, list):
            raise Untransportable("a sequence value expected")
        base = t
        while base.kind in ("ref", "box") and base.inner is not None and base.inner.kind not in ("named",):
            if base.inner.kind in ("slice", "vec", "array", "str", "string"):
                break
            base = base.inner
        inner_t = base.inner if base.kind != "ref" else base.inner
        seq = base if base.kind in ("slice", "vec", "array") else (base.inner if base.kind == "ref" else base)
        el_rust = str(seq.inner) if seq is not None and seq.inner is not None else "u8"
        items = [self.value(s.inner, el_rust, x) for x in v]
        if seq.kind == "vec":
            expr = f"vec![{', '.join(items)}]"
            if t.kind == "ref":
                return f"&mut {self.binding(expr)}" if t.mut and not self.compare else f"&{expr}"
            return expr
        arr = f"[{', '.join(items)}]" if items else f"[{self._zero(el_rust)}; 0]"
        if t.kind == "ref":
            return f"&mut {self.binding(arr)}[..]" if t.mut and not self.compare else f"&{arr}[..]"
        return arr

    @staticmethod
    def _zero(el: str) -> str:
        return f"0{el}" if el in _RANGES else "Default::default()"


def _binding_of(expr: str) -> str | None:
    """`&mut b3[..]` / `&mut b3` / `Some(&mut b3[..])` -> b3 (the binding whose post-state to check)."""
    m = re.search(r"&mut (\w+)", expr)
    return m.group(1) if m else None


def render_test(name: str, fn: str, params: list, ret: Shape | None, rec: dict, desc: str = "") -> str:
    """One `#[test]` for one recorded call. `params`: Shapes.params(fn). Raises Untransportable."""
    lit = Lit("v")
    args, posts = [], []
    pre, post = rec.get("pre") or {}, rec.get("post") or {}
    for cn, ct, s, rname in params:
        if s is None:
            continue
        if rname not in pre:
            raise Untransportable(f"parameter {rname} was not recorded")
        expr = lit.value(s, s.rust, pre[rname])
        args.append(expr)
        if rname in post and not (isinstance(post[rname], dict) and post[rname].get("null")):
            b = _binding_of(expr)
            if b is None:
                raise Untransportable(f"{rname}: a written value without a binding")
            t = _strip_opt(parse_rtype(s.rust))
            inner_t = t.inner if t.kind == "ref" else t
            target = s.inner if s.kind == "opt" else s
            if target.kind == "deref":
                target = target.inner
            check = Lit("p", compare=True)
            want = check.value(target, str(inner_t), post[rname])
            # a binding that holds a reference (a `&mut &mut [u8]` cursor) is compared through it
            actual = f"&*{b}" if str(inner_t).lstrip().startswith("&") else b
            posts.append(f"assert_eq!({actual}, {want}, \"post-state of {rname}\");")
    call = f"{fn}({', '.join(args)})"
    lines = [f"#[test]", f"fn {name}() {{"] + (["    // " + desc] if desc else []) + ["    " + s for s in lit.setup]
    if ret is not None and rec.get("ret") is not None:
        rt = parse_rtype(ret.rust)
        check = Lit("r", compare=True)
        want = check.value(ret, ret.rust, rec["ret"])
        # a returned &mut (hydra's cursor) is compared through a shared reborrow
        actual = ("&*__r" if rt.kind == "ref" and rt.mut else
                  "__r.as_deref()" if rt.kind == "opt" and rt.inner is not None and rt.inner.kind == "ref" and rt.inner.mut
                  else "__r")
        lines += [f"    let __r = {call};", f"    assert_eq!({actual}, {want}, \"result\");"]
    else:
        lines.append(f"    {call};")
    lines += ["    " + p for p in posts] + ["}"]
    return "\n".join(lines)

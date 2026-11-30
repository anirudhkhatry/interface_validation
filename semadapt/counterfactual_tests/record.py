"""Record every interface call a C driver makes, at the boundary, as the migration types see it.

For each interface function f the linker is asked to wrap it (`-Wl,--wrap=f`) and the driver's
translation unit gets a `__wrap_f` that prints the arguments (pre-state), calls `__real_f`, and
prints the result and the post-state of what f may write. Calls inside the library are not
wrapped: only the driver's calls cross the boundary, which is what a Rust test of f will make.

What is printed for a value is its *shape*, derived from its C type and its migration type (so it
is exactly what `transport.py` can turn into a Rust value):

  Scalar        C integer / float with a scalar Rust type             -> number
  Str           C char* with &str / String / a byte slice without a length: the bytes before NUL
  Slice(e, n)   pointer with a length (`len_of`, a view group, a field `len_of`): n elements
  Deref(e)      pointer to one value with &T / &mut T / Box<T>        -> that value
  Struct(tag)   a mapped C struct (by value or behind a pointer)      -> its mapped fields
  Opt(s)        an Option around any of these: NULL is {"null": 1}

Lines are printed to stdout as `@@RMT <json>`; anything else the driver prints is ignored. A value
the shapes cannot describe makes the function *not recordable* (reported, never guessed).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from ..mtypes.c_to_rust.rtypes import parse_rtype
from ..types import CFloat, CFunPtr, CInt, CPtr, CStruct, CVoid

PREFIX = "@@RMT "                # a call begins: {"f": .., "pre": {..}}
CLOSE = "@@RMT+"                 # the innermost open call ends: {"ret": .., "post": {..}}
MAX_DEPTH = 6                    # recursive structs (linked nodes) are followed this deep


class Unrecordable(Exception):
    pass


# ------------------------------------------------------------------ shapes


@dataclass
class Shape:
    kind: str                     # scalar | str | slice | deref | struct | opt
    ctype: object = None          # the C type of the value (for scalars: CInt / CFloat)
    rust: str = ""                # the Rust type text
    inner: "Shape | None" = None  # slice element / deref target / opt payload
    length: str = ""              # slice: the C expression of its length (a parameter / sibling field)
    tag: str = ""                 # struct: C tag
    fields: list = field(default_factory=list)   # struct: [(c field, rust field, Shape)]
    rust_name: str = ""           # struct: Rust name
    byte: bool = False            # scalar: a C char seen as a u8 / i8 byte
    boolean: bool = False         # scalar: a C int seen as bool
    generic: bool = False         # struct: its Rust mapping has generic parameters (a PhantomData field)


def _rust_of(entry) -> str | None:
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        return entry.get("type")
    return None


class Shapes:
    """Shapes of one project's interface from its accepted proposal and its C types."""

    def __init__(self, doc: dict, funcs: dict):
        self.doc, self.funcs = doc, funcs
        self.structs = dict(getattr(funcs, "structs", {}) or {})
        self.mapping = {}                         # C tag -> (rust name, {field: type text}, {field: len_of})
        self.generic: set = set()                 # C tags whose Rust mapping has generic parameters
        for key, st in (doc.get("structs") or {}).items():
            cs = self.structs.get(key)
            if not isinstance(cs, CStruct):
                continue
            fields, lens = {}, {}
            for f, v in (st.get("fields") or {}).items():
                if isinstance(v, dict) and "len_of" in v:
                    lens[v["len_of"]] = f
                    continue
                t = _rust_of(v)
                if t:
                    fields[f] = t
            name = re.sub(r"<.*>", "", st.get("rust", key)).strip()
            self.mapping[cs.name] = (name, fields, lens)
            if "<" in st.get("rust", key):
                self.generic.add(cs.name)            # stubs give it a PhantomData field `_p`

    # -- per function
    def params(self, f: str) -> list:
        """[(C name, C type, Shape | None, rust param name | None)]: None shape = no Rust parameter
        of its own (a `len_of` length, a member of a group other than its pointer)."""
        lf = self.funcs[f]
        entry = (self.doc.get("functions") or {}).get(f) or {}
        ps = entry.get("params") or {}
        lens = {}                                 # pointer parameter -> its length parameter
        groups = {}
        for k, v in ps.items():
            if isinstance(v, dict) and "len_of" in v:
                lens[v["len_of"]] = k
            if k.strip().startswith("(") and isinstance(v, dict):
                members = [m.strip() for m in k.strip()[1:-1].split(",") if m.strip()]
                m = re.search(r"\w+'\s*==\s*\(?\*?(\w+)\)?\s*\[\s*0\s*\.\.\s*\*?(\w+)\s*\]", v.get("relation", ""))
                if not m or len(members) < 2:
                    raise Unrecordable(f"{f}: group {k} without a slice view")
                groups[m.group(1)] = (m.group(2), v.get("type", ""), v.get("name", members[0]), members)
        out = []
        grouped = {m for g in groups.values() for m in g[3]}
        lengths = set(lens.values())
        for n, ct in lf.params:
            if n in lengths or (n in grouped and n not in groups):
                out.append((n, ct, None, None))
                continue
            if n in groups:
                ln, rt, rname, _ = groups[n]
                out.append((n, ct, self.shape(ct, rt, length=ln), rname))
                continue
            rt = _rust_of(ps.get(n))
            if rt is None:
                raise Unrecordable(f"{f}: parameter {n} has no plain type in the proposal")
            out.append((n, ct, self.shape(ct, rt, length=lens.get(n, "")), n))
        return out

    def ret(self, f: str) -> Shape | None:
        lf = self.funcs[f]
        if isinstance(lf.ret, CVoid):
            return None
        rt = _rust_of(((self.doc.get("functions") or {}).get(f) or {}).get("ret"))
        if rt is None or rt.strip() == "()":
            return None
        return self.shape(lf.ret, rt)

    # -- one value
    def shape(self, ct, rust: str, length: str = "", depth: int = 0) -> Shape:
        if depth > MAX_DEPTH:
            raise Unrecordable("type nesting too deep")
        t = parse_rtype(rust)
        if t.kind == "opt":
            if not isinstance(ct, CPtr) and not isinstance(ct, CFunPtr):
                raise Unrecordable(f"{rust} for a C {ct}: an Option of a non-pointer needs a relation")
            return Shape("opt", ct, rust, self.shape(ct, str(t.inner), length, depth + 1))
        if isinstance(ct, (CInt, CFloat)):
            if t.kind != "scalar" and not (t.kind == "named" and t.name in ("f32", "f64")):
                raise Unrecordable(f"{rust} for a C {ct}")
            return Shape("scalar", ct, rust, byte=isinstance(ct, CInt) and ct.bits == 8 and t.name in ("u8", "i8"),
                         boolean=t.name == "bool")
        if isinstance(ct, CStruct):
            return self._struct(ct, rust, depth)
        if isinstance(ct, CPtr):
            el = ct.elem
            # the sequence this pointer stands for, if any: the type itself or behind ONE reference
            # (`&mut &mut [u8]` is a pointer to a pointer: a single value, the inner pointer)
            seqs = ("slice", "vec", "array", "str", "string")
            seq = t if t.kind in seqs else t.inner if t.kind in ("ref", "box") and t.inner is not None \
                and t.inner.kind in seqs else None
            if length:
                if seq is None:
                    raise Unrecordable(f"{rust} with a length is not a sequence")
                inner = seq.inner if seq.inner is not None else parse_rtype("u8")
                return Shape("slice", ct, rust, self.shape(el, str(inner), depth=depth + 1), length=length)
            if isinstance(el, CInt) and el.bits == 8 and seq is not None and seq.kind in ("str", "string", "slice", "vec") or \
                    t.kind == "named" and t.name in ("CStr", "CString") or "CStr" in rust:
                return Shape("str", ct, rust)
            if seq is not None and seq.kind == "array" and seq.name.isdigit():
                inner = self.shape(el, str(seq.inner), depth=depth + 1)
                return Shape("slice", ct, rust, inner, length=seq.name)
            if seq is not None and seq.kind in ("slice", "vec", "array"):
                # its length is in no parameter, field or type: recording one element would misstate it
                raise Unrecordable(f"{rust} for a C {ct}: a sequence whose length the interface does not give")
            if t.kind in ("ref", "box") and t.inner is not None:
                return Shape("deref", ct, rust, self.shape(el, str(t.inner), depth=depth + 1))
            raise Unrecordable(f"{rust} for a C {ct}")
        raise Unrecordable(f"{rust} for a C {ct}")

    def _struct(self, cs: CStruct, rust: str, depth: int) -> Shape:
        if cs.name not in self.mapping:
            raise Unrecordable(f"struct {cs.name} has no mapping")
        name, fields, lens = self.mapping[cs.name]
        out = []
        for f, rt in fields.items():
            try:
                fct = cs.field(f)
            except KeyError:
                raise Unrecordable(f"struct {cs.name} has no field {f}")
            out.append((f, f, self.shape(fct, rt, length=lens.get(f, ""), depth=depth + 1)))
        return Shape("struct", cs, rust, tag=cs.name, fields=out, rust_name=name, generic=cs.name in self.generic)


# ------------------------------------------------------------------ C code


def mask(text: str) -> str:
    """`text` with comments, string and character literals blanked (same length, newlines kept), so
    declarations can be found by position without being fooled by a comment or a string."""
    out, i, n = list(text), 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
        elif c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            for k in range(i + 1, min(j, n)):
                out[k] = " "
            i = j + 1
        else:
            i += 1
    return "".join(out)


@dataclass
class Definition:
    name: str
    start: int            # where the declaration (return type) begins
    name_at: int          # where the function name is
    head: str             # the declaration up to and including `)`, as written
    ret: str              # the return type, without storage class
    storage: str          # "static" / "static inline" / "" ...
    params: list          # [(declaration text, name)]


def definition(name: str, text: str, masked: str | None = None) -> Definition | None:
    """The definition of function `name` in one C text (None if it is only declared or absent)."""
    masked = mask(text) if masked is None else masked
    for m in re.finditer(r"(^|[;}\n])([^;{}#]*?)\b" + re.escape(name) + r"\s*\(", masked):
        head_ret = m.group(2)
        if not head_ret.strip() or re.search(r"\breturn\b|=|\bif\b|\bwhile\b|\bfor\b|\bsizeof\b|[,(]", head_ret):
            continue
        i = m.end()
        depth, j = 1, i
        while j < len(masked) and depth:
            depth += masked[j] == "("
            depth -= masked[j] == ")"
            j += 1
        if not masked[j:j + 400].lstrip().startswith("{"):
            continue
        start = m.start(2)
        while start < m.end(2) and masked[start] in " \t\n":
            start += 1
        name_at = masked.index(name, m.end(2) - 1 if m.end(2) else 0, m.end())
        ret_words = " ".join(text[start:name_at].split())
        storage = " ".join(w for w in ret_words.split() if w in ("static", "inline", "__inline__", "__inline", "extern"))
        ret = re.sub(r"\b(static|inline|extern|__inline__|__inline)\b|__attribute__\s*\(\(.*?\)\)", "", ret_words).strip()
        params_text = text[i:j - 1]
        return Definition(name, start, name_at, text[start:j], ret, storage, _params(name, params_text))
    return None


def _params(name: str, params: str) -> list:
    ps = []
    if " ".join(mask(params).split()) in ("", "void"):
        return ps
    depth, cur, parts = 0, "", []
    for ch in params:
        depth += ch in "(["
        depth -= ch in ")]"
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    for k, p in enumerate(parts):
        p = " ".join(mask(p).split())
        if p == "...":
            raise Unrecordable(f"{name} is variadic")
        m = re.search(r"\(\s*\*\s*(\w+)\s*\)", p) or re.search(r"(\w+)\s*(\[[^\]]*\])*\s*$", p)
        if not m:
            raise Unrecordable(f"{name}: cannot read parameter {p!r}")
        ps.append((p, m.group(1)))
    return ps


HEADER = "#include <stddef.h>\n#include <stdint.h>\n#include <stdio.h>\n#include <string.h>\n#include <stdlib.h>\n"

_PRELUDE = r"""
static void __rmt_str(const char *s) {
  if (!s) { printf("{\"null\":1}"); return; }
  printf("[");
  for (size_t i = 0; s[i]; i++) printf(i ? ",%d" : "%d", (unsigned char)s[i]);
  printf("]");
}
static void __rmt_f(double v) {
  if (v != v) printf("\"nan\""); else if (v > 1e308) printf("\"inf\""); else if (v < -1e308) printf("\"-inf\"");
  else printf("%.17g", v);
}
"""


class CGen:
    """C code for the wrappers of one project's interface functions."""

    def __init__(self, shapes: Shapes):
        self.shapes = shapes
        self.printers: dict = {}               # struct tag -> printer function name
        self.printer_code: dict = {}           # printer name -> its code (emitted with the wrappers)

    def scalar(self, s: Shape, expr: str) -> str:
        ct = s.ctype
        if isinstance(ct, CFloat):
            return f"__rmt_f((double)({expr}));"
        if isinstance(ct, CInt) and not ct.signed:
            return f'printf("%llu", (unsigned long long)({expr}));'
        return f'printf("%lld", (long long)({expr}));'

    def emit(self, s: Shape, expr: str, depth: str = "0") -> str:
        """C statements printing the value `expr` (an lvalue / rvalue of the shape's C type)."""
        if s.kind == "scalar":
            return self.scalar(s, expr)
        if s.kind == "str":
            return f"__rmt_str((const char *)({expr}));"
        if s.kind == "opt":
            return f'if (!({expr})) printf("{{\\"null\\":1}}"); else {{ {self.emit(s.inner, expr, depth)} }}'
        if s.kind == "deref":
            if s.inner.kind == "struct":
                return f'if (!({expr})) printf("{{\\"null\\":1}}"); else {self.printer(s.inner)}({expr}, {depth} + 1);'
            return f'if (!({expr})) printf("{{\\"null\\":1}}"); else {{ {self.emit(s.inner, "(*(" + expr + "))", depth)} }}'
        if s.kind == "slice":
            el = s.inner
            body = (f"{self.printer(el)}(&({expr})[__i], {depth} + 1);" if el.kind == "struct"
                    else self.emit(el, f"({expr})[__i]", depth))
            return (f'if (!({expr})) printf("{{\\"null\\":1}}"); else {{ printf("["); '
                    f'for (long long __i = 0; __i < (long long)({s.length}); __i++) {{ if (__i) printf(","); {body} }} '
                    f'printf("]"); }}')
        if s.kind == "struct":
            return f"{self.printer(s)}(&({expr}), {depth} + 1);"
        raise Unrecordable(s.kind)

    def printer(self, s: Shape) -> str:
        """A printer function for a mapped struct (by pointer), generated once per tag."""
        if s.tag in self.printers:
            return self.printers[s.tag]
        name = f"__rmt_pr_{re.sub(r'[^A-Za-z0-9_]', '_', s.tag)}"
        self.printers[s.tag] = name
        ctype = str(s.ctype)
        decl = f"static void {name}(const {ctype} *p, int depth);"
        parts = []
        for i, (cf, _, fs) in enumerate(s.fields):
            length = fs.length
            if fs.kind == "slice" and re.fullmatch(r"[A-Za-z_]\w*", length or "") and not length.isdigit():
                fs = Shape(**{**fs.__dict__, "length": f"p->{length}"})
            parts.append(f'printf("{"," if i else ""}\\"{cf}\\":"); {self.emit(fs, "p->" + cf, "depth")}')
        body = " ".join(parts)
        self.printer_code[name] = decl + "\n" + (f"static void {name}(const {ctype} *p, int depth) {{ "
                                                  f'if (depth > {MAX_DEPTH}) {{ printf("{{\\"trunc\\":1}}"); return; }} '
                                                  f'printf("{{"); {body} printf("}}"); }}')
        return name

    def wrapper(self, d: Definition) -> str:
        """A recording function with f's own signature and linkage, calling the renamed original."""
        f = d.name
        params = self.shapes.params(f)
        if len(params) != len(d.params):
            raise Unrecordable(f"{f}: {len(d.params)} declared parameters, {len(params)} in the C types")
        rs = self.shapes.ret(f)
        plist = ", ".join(p for p, _ in d.params) or "void"
        args = ", ".join(nm for _, nm in d.params)
        void = d.ret.strip() == "void"
        names = {c: nm for (c, _, _, _), (_, nm) in zip(params, d.params)}
        pre, post = [], []
        for (cn, ct, s, rname), (_, nm) in zip(params, d.params):
            if s is None:
                continue
            s2 = _rename_lengths(s, names)
            pre.append(f'printf("{"," if pre else ""}\\"{rname}\\":"); {self.emit(s2, nm)}')
            if _writes(s2):
                post.append(f'printf("{"," if post else ""}\\"{rname}\\":"); {self.emit(s2, nm)}')
        storage = " ".join(w for w in d.storage.split() if w == "static")
        call = f"__rmt_real_{f}({args})"
        return "\n".join([
            f"{storage} {d.ret} {f}({plist}) {{".strip(),
            f'  printf("{PREFIX}{{\\"f\\":\\"{f}\\",\\"pre\\":{{"); ' + " ".join(pre) + ' printf("}}\\n"); fflush(stdout);',
            f"  {call};" if void else f"  {d.ret} __r = {call};",
            f'  printf("{CLOSE}{{\\"ret\\":");',
            (f"  {self.emit(rs, '__r')}" if rs is not None and not void else '  printf("null");'),
            '  printf(",\\"post\\":{"); ' + " ".join(post) + ' printf("}}\\n"); fflush(stdout);',
            "  return;" if void else "  return __r;",
            "}"])

    def instrument(self, text: str, functions: list) -> tuple:
        """(instrumented text, [functions instrumented here], {function: why not}): every interface
        function defined in this C text is renamed `__rmt_real_f` and a recording `f` (same signature
        and linkage) is appended, with a prototype of it where the original was, so earlier calls and
        recursive calls go through it. Calls from anywhere (the driver, the library) are recorded."""
        masked = mask(text)
        self.printers, self.printer_code = {}, {}       # each file gets its own (guarded) printers
        defs, why = [], {}
        for f in functions:
            try:
                d = definition(f, text, masked)
            except Unrecordable as e:
                why[f] = str(e)
                continue
            if d is None:
                continue
            try:
                body = self.wrapper(d)
            except (Unrecordable, KeyError) as e:
                why[f] = str(e)
                continue
            defs.append((d, body))
        if not defs:
            return text, [], why
        out = text
        for d, _ in sorted(defs, key=lambda x: -x[0].start):
            proto = d.head + ";\n"
            renamed = out[:d.name_at] + f"__rmt_real_{d.name}" + out[d.name_at + len(d.name):]
            out = renamed[:d.start] + proto + renamed[d.start:]
        tail = ["", "/* ---- recording wrappers (semadapt.counterfactual_tests.record) ---- */",
                "#include <stdio.h>", "#include <string.h>", _guard("__RMT_PRELUDE", _PRELUDE)]
        tail += [_guard(f"__RMT_{name.upper()}", code) for name, code in self.printer_code.items()]
        tail += [body for _, body in defs]
        self.printer_code.clear()
        return out + "\n".join(tail) + "\n", [d.name for d, _ in defs], why


def _guard(sym: str, code: str) -> str:
    return f"#ifndef {sym}\n#define {sym}\n{code}\n#endif"


def _rename_lengths(s: Shape, names: dict) -> Shape:
    """A slice length that names a C parameter, as the parameter is spelled in this definition."""
    if s.kind == "slice" and s.length in names:
        return Shape(**{**s.__dict__, "length": names[s.length]})
    if s.kind == "opt" and s.inner is not None:
        return Shape(**{**s.__dict__, "inner": _rename_lengths(s.inner, names)})
    return s


def _writes(s: Shape) -> bool:
    """Whether the callee may write through this value (its post-state is observed)."""
    t = parse_rtype(s.rust)
    while t.kind == "opt" and t.inner is not None:
        t = t.inner
    if t.kind == "ref":
        return t.mut
    return t.kind == "box"


# ------------------------------------------------------------------ logs


def calls(stdout: str) -> list:
    """The recorded calls of one run, in the order they began (nested calls, an interface function
    calling another, are paired with a stack). A call that never ended (a crash inside it) is kept
    with "ret" missing."""
    out, stack = [], []
    for line in stdout.splitlines():
        if line.startswith(PREFIX):
            try:
                c = json.loads(line[len(PREFIX):])
            except json.JSONDecodeError:
                c = {"garbled": line[len(PREFIX):][:200]}
            c["depth"] = len(stack)
            out.append(c)
            stack.append(c)
        elif line.startswith(CLOSE) and stack:
            c = stack.pop()
            try:
                c.update(json.loads(line[len(CLOSE):]))
            except json.JSONDecodeError:
                c["garbled"] = line[len(CLOSE):][:200]
    return out


def observations(calls_: list) -> list:
    """What a kill compares: each call's function, inputs, result and post-state."""
    return [(c.get("f"), json.dumps(c.get("pre"), sort_keys=True), json.dumps(c.get("ret"), sort_keys=True),
             json.dumps(c.get("post"), sort_keys=True)) for c in calls_]

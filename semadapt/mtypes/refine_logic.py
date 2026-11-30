"""The refinement logic of docs/mtypes_notes/design-refinements.md §2: parser, AST, the Rust sorts and
the z3 encoding of a relation ψ(c, r) between C values and the Rust value of a slot.

    relation ψ ::= atom | ψ && ψ | ψ || ψ | !ψ | ψ => ψ | ψ <=> ψ | (ψ) | true | false
    atom       ::= term op term                                   op ∈ == != < <= > >=
                 | none(x') | is_none(x') | is_some(x') | is_ok(x') | is_err(x')
                 | x' == cterm[lo..hi]                             (the slice view, below)
    term       ::= cterm | rterm | term (+|-|*|/|%) term | -term
    cterm      ::= C name | cterm->f | cterm.f | *cterm | cterm[k] | NULL | enum constant | integer
    rterm      ::= x' | some(x') | ok(x') | err(x') | len(x') | cap(x') | variant(x') | discr(x')
                 | x'.f | Enum::Variant

The slice view `v' == a[lo..hi]` (docs/mtypes_notes/design-sequences.md) says the Rust sequence v' is
the C memory a[lo], ..., a[hi - 1]: len(v') == hi - lo, and element k of v' is a[lo + k] (identity
under the element types). The formula only fixes the length and where the elements live
(`origin`, `off` of the Seq); refine.py relates each element the C code reads to `elem'(v', k)`.

`x'` is the Rust value of the slot named x (the prime marks the Rust side). The module knows nothing
about C programs: C-side sub-terms are handed to the caller's environment (`Env.c_node`), which turns
them into z3 terms of the C state; Rust-side names and fields likewise (`Env.rust_name`,
`Env.rust_field`). See semadapt/mtypes/refine.py for the environments and the VCs.

Rust sorts (§4 of the design): pointers (C and Rust references to objects) share one uninterpreted
sort `Ptr` with a distinguished `NULL`; `Option`, `Result`, enums and `()` are z3 datatypes; slices,
`Vec`, `String`, `&str` are one datatype `Seq` with integer fields `len` and `cap`; Rust
integers, `bool` and `char` are z3 integers with their ranges.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import z3

from .core import RComp
from .config import current as _config


class RefineError(Exception):
    """A relation (or a Rust type) the logic cannot express: reported as unsupported, never dropped."""


# ------------------------------------------------------------------ AST


@dataclass(frozen=True)
class Num:
    value: int


@dataclass(frozen=True)
class NullC:
    pass


@dataclass(frozen=True)
class BoolC:
    value: bool


@dataclass(frozen=True)
class Name:
    id: str
    primed: bool = False


@dataclass(frozen=True)
class Path:
    enum: str
    variant: str


@dataclass(frozen=True)
class Field:
    base: object
    name: str
    arrow: bool


@dataclass(frozen=True)
class Index:
    base: object
    index: object


@dataclass(frozen=True)
class Un:
    op: str          # "!", "-", "*"
    a: object


@dataclass(frozen=True)
class Bin:
    op: str
    a: object
    b: object


@dataclass(frozen=True)
class App:
    fn: str
    args: tuple


@dataclass(frozen=True)
class Ctor:
    """None / Some(e) / Ok(e) / Err(e) (sugar: only on the right of `x' ==`)."""
    name: str
    args: tuple


@dataclass(frozen=True)
class Tern:
    cond: object
    a: object
    b: object


@dataclass(frozen=True)
class Slice:
    """C memory base[lo..hi] (only as the right side of a view `x' == base[lo..hi]`)."""
    base: object
    lo: object
    hi: object


@dataclass(frozen=True)
class View:
    """`rust == base[lo..hi]`: the Rust sequence is the C memory base[lo], ..., base[hi - 1]."""
    rust: object
    base: object
    lo: object
    hi: object


RUST_FNS = {"none", "is_none", "is_some", "some", "ok", "err", "is_ok", "is_err", "len", "cap",
            "variant", "discr"}
_CMPS = ("==", "!=", "<", "<=", ">", ">=")
BUILTIN_CONSTS = {
    "SIZE_MAX": (1 << 64) - 1, "UINT64_MAX": (1 << 64) - 1, "UINT32_MAX": (1 << 32) - 1,
    "UINT_MAX": (1 << 32) - 1, "INT_MAX": (1 << 31) - 1, "INT_MIN": -(1 << 31),
    "INT32_MAX": (1 << 31) - 1, "INT32_MIN": -(1 << 31), "INT64_MAX": (1 << 63) - 1,
    "INT64_MIN": -(1 << 63), "LONG_MAX": (1 << 63) - 1, "LONG_MIN": -(1 << 63),
    "SSIZE_MAX": (1 << 63) - 1, "UINT8_MAX": 255, "UINT16_MAX": 65535, "CHAR_MAX": 127,
}


def show(n) -> str:
    """The relation (or sub-term) as text."""
    if isinstance(n, Num):
        return str(n.value)
    if isinstance(n, NullC):
        return "NULL"
    if isinstance(n, BoolC):
        return "true" if n.value else "false"
    if isinstance(n, Name):
        return n.id + ("'" if n.primed else "")
    if isinstance(n, Path):
        return f"{n.enum}::{n.variant}"
    if isinstance(n, Field):
        return f"{show(n.base)}{'->' if n.arrow else '.'}{n.name}"
    if isinstance(n, Index):
        return f"{show(n.base)}[{show(n.index)}]"
    if isinstance(n, Un):
        return f"{n.op}{show(n.a)}" if isinstance(n.a, (Name, Num, App, Field)) else f"{n.op}({show(n.a)})"
    if isinstance(n, Bin):
        return f"({show(n.a)} {n.op} {show(n.b)})"
    if isinstance(n, App):
        return f"{n.fn}({', '.join(show(a) for a in n.args)})"
    if isinstance(n, Ctor):
        return n.name if n.name == "None" else f"{n.name}({', '.join(show(a) for a in n.args)})"
    if isinstance(n, Tern):
        return f"({show(n.cond)} ? {show(n.a)} : {show(n.b)})"
    if isinstance(n, (Slice, View)):
        b = f"({show(n.base)})" if isinstance(n.base, Un) else show(n.base)
        s = f"{b}[{show(n.lo)}..{show(n.hi)}]"
        return s if isinstance(n, Slice) else f"{show(n.rust)} == {s}"
    return str(n)


# ------------------------------------------------------------------ parser

_TOK = re.compile(r"\s*(?:(<=>|=>|==|!=|<=|>=|&&|\|\||->|::|\.\.)|([A-Za-z_]\w*)('?)|"
                  r"(0[xX][0-9a-fA-F]+|\d+)[uUlL]*|(\S))")


def _tokens(text: str) -> list:
    out, pos = [], 0
    text = text.rstrip()
    while pos < len(text):
        m = _TOK.match(text, pos)
        if not m or m.end() == pos:
            break
        pos = m.end()
        if m.group(1):
            out.append(("op", m.group(1)))
        elif m.group(2):
            out.append(("id", m.group(2), bool(m.group(3))))
        elif m.group(4):
            out.append(("num", int(m.group(4), 0)))
        elif m.group(5):
            out.append(("op", m.group(5)))
    return out


class _Parser:
    def __init__(self, text: str):
        self.text, self.toks, self.i = text, _tokens(text), 0

    def peek(self, k: int = 0):
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else ("eof",)

    def is_op(self, *ops) -> bool:
        t = self.peek()
        return t[0] == "op" and t[1] in ops

    def take(self):
        t = self.peek()
        self.i += 1
        return t

    def expect(self, op: str):
        if not self.is_op(op):
            raise RefineError(f"cannot parse relation `{self.text}`: expected `{op}` at token {self.i + 1}")
        self.take()

    def tern(self):
        e = self.iff0()
        if self.is_op("?"):
            self.take()
            a = self.tern()
            self.expect(":")
            b = self.tern()
            return Tern(e, a, b)
        return e

    def iff(self):
        return self.tern()

    def iff0(self):
        e = self.imp()
        while self.is_op("<=>"):
            self.take()
            e = Bin("<=>", e, self.imp())
        return e

    def imp(self):
        e = self.or_()
        if self.is_op("=>"):
            self.take()
            return Bin("=>", e, self.imp())
        return e

    def or_(self):
        e = self.and_()
        while self.is_op("||"):
            self.take()
            e = Bin("||", e, self.and_())
        return e

    def and_(self):
        e = self.cmp()
        while self.is_op("&&"):
            self.take()
            e = Bin("&&", e, self.cmp())
        return e

    def cmp(self):
        e = self.add()
        if self.is_op(*_CMPS):
            op = self.take()[1]
            e = Bin(op, e, self.add())
        return e

    def add(self):
        e = self.mul()
        while self.is_op("+", "-"):
            op = self.take()[1]
            e = Bin(op, e, self.mul())
        return e

    def mul(self):
        e = self.un()
        while self.is_op("*", "/", "%"):
            op = self.take()[1]
            e = Bin(op, e, self.un())
        return e

    def un(self):
        if self.is_op("!", "-", "*", "&") and (_config().array_pointers or not self.is_op("&")):
            op = self.take()[1]
            return Un(op, self.un())
        if self.is_op("(") and _config().array_pointers:
            ty = self.cast_type()
            if ty is not None:
                return Un(f"({ty})", self.un())
        return self.postfix()

    def cast_type(self):
        """At `(`: the C type of a cast `(unsigned char) x`, `(struct node *) p` (consumed), or None
        (a parenthesised expression). Only C type words count, and an expression must follow."""
        j, words = 1, []
        while self.peek(j)[0] == "id" or self.peek(j) == ("op", "*"):
            t = self.peek(j)
            words.append(t[1] if t[0] == "id" else "*")
            if t[0] == "id" and t[2]:
                return None                     # a primed name: a Rust value, not a type
            j += 1
        if self.peek(j) != ("op", ")") or not words:
            return None
        ids = [w for w in words if w != "*"]
        ok = bool(ids) and all(w in _TYPE_WORDS or w.endswith("_t") for w in ids if w != "struct") \
            if "struct" not in ids else ids[0] in ("struct", "const") and len(ids) >= 2
        nxt = self.peek(j + 1)
        starts = nxt[0] in ("id", "num") or nxt in (("op", "("), ("op", "-"), ("op", "!"), ("op", "*"), ("op", "&"))
        if not (ok and starts):
            return None
        self.i += j + 1
        return " ".join(w for w in words if w != "*") + (" " + "*" * words.count("*") if "*" in words else "")

    def postfix(self):
        e = self.primary()
        while True:
            if self.is_op("->", "."):
                arrow = self.take()[1] == "->"
                t = self.take()
                if t[0] != "id":
                    raise RefineError(f"cannot parse relation `{self.text}`: a field name must follow")
                e = Field(e, t[1], arrow)
            elif self.is_op("["):
                self.take()
                k = self.iff()
                if self.is_op(".."):
                    self.take()
                    hi = self.iff()
                    self.expect("]")
                    e = Slice(e, k, hi)
                    continue
                self.expect("]")
                e = Index(e, k)
            else:
                return e

    def primary(self):
        t = self.take()
        if t[0] == "num":
            return Num(t[1])
        if t[0] == "op" and t[1] == "(":
            e = self.iff()
            self.expect(")")
            return e
        if t[0] == "id":
            name, primed = t[1], t[2]
            if not primed and name == "NULL":
                return NullC()
            if not primed and name in ("true", "false"):
                return BoolC(name == "true")
            if not primed and self.is_op("::"):
                self.take()
                v = self.take()
                if v[0] != "id":
                    raise RefineError(f"cannot parse relation `{self.text}`: a variant must follow `::`")
                return Path(name, v[1])
            if not primed and name == "None":
                return Ctor("None", ())
            if not primed and name in ("Some", "Ok", "Err") and self.is_op("("):
                self.take()
                if self.is_op(")"):
                    self.take()
                    return Ctor(name, ())
                if self.is_op("(") and self.peek(1) == ("op", ")"):
                    self.take(), self.take()
                    self.expect(")")
                    return Ctor(name, ())
                args = [self.iff()]
                self.expect(")")
                return Ctor(name, tuple(args))
            if not primed and name in RUST_FNS and self.is_op("("):
                self.take()
                args = [self.iff()]
                while self.is_op(","):
                    self.take()
                    args.append(self.iff())
                self.expect(")")
                return App(name, tuple(args))
            return Name(name, primed)
        raise RefineError(f"cannot parse relation `{self.text}`: unexpected `{t[1] if len(t) > 1 else 'end'}`")


_PARSED: dict = {}


def parse(text: str):
    """The relation as an AST (cached; per condition array_pointers, which adds `&` and casts)."""
    key = (text, _config().array_pointers)
    if key not in _PARSED:
        p = _Parser(text)
        if not p.toks:
            raise RefineError("empty relation")
        e = p.iff()
        if p.peek()[0] != "eof":
            raise RefineError(f"cannot parse relation `{text}`: unexpected `{p.peek()[1]}`")
        _PARSED[key] = desugar(e)
    return _PARSED[key]


def _is_ctor_form(n) -> bool:
    return isinstance(n, Ctor) or (isinstance(n, Tern) and _is_ctor_form(n.a) and _is_ctor_form(n.b))


def _eq_ctor(x, rhs):
    """x' == rhs, rhs a constructor or a ternary of constructors, as a formula."""
    if isinstance(rhs, Tern):
        return Bin("&&", Bin("=>", rhs.cond, _eq_ctor(x, rhs.a)),
                   Bin("=>", Un("!", rhs.cond), _eq_ctor(x, rhs.b)))
    test = {"None": "none", "Some": "is_some", "Ok": "is_ok", "Err": "is_err"}[rhs.name]
    if rhs.name == "None" or not rhs.args:
        return App(test, (x,))
    get = {"Some": "some", "Ok": "ok", "Err": "err"}[rhs.name]
    return Bin("&&", App(test, (x,)), Bin("==", App(get, (x,)), rhs.args[0]))


def desugar(n):
    """`x' == (c ? None : Some(e))`, `x' == Ok(e)`, ... into the none/some/is_ok/... form;
    `x' == a[lo..hi]` into a View."""
    if isinstance(n, Bin) and n.op == "==" and (isinstance(n.a, Slice) or isinstance(n.b, Slice)):
        x, sl = (n.a, n.b) if isinstance(n.b, Slice) else (n.b, n.a)
        if isinstance(x, Slice) or not is_rust(x):
            raise RefineError(f"`{show(n)}`: a C slice a[lo..hi] may only be compared with a Rust "
                              f"sequence: `v' == a[lo..hi]`")
        return View(desugar(x), desugar(sl.base), desugar(sl.lo), desugar(sl.hi))
    if isinstance(n, Slice):
        raise RefineError(f"`{show(n)}`: a C slice a[lo..hi] may only appear as `v' == a[lo..hi]`")
    if isinstance(n, Bin) and n.op in ("==", "!=") and (_is_ctor_form(n.b) or _is_ctor_form(n.a)):
        x, rhs = (n.a, n.b) if _is_ctor_form(n.b) else (n.b, n.a)
        if not (is_rust(x) and not _is_ctor_form(x)):
            raise RefineError(f"`{show(n)}`: None/Some/Ok/Err may only be compared with a Rust value")
        f = _eq_ctor(desugar(x), desugar_ctor(rhs))
        return f if n.op == "==" else Un("!", f)
    if isinstance(n, Ctor):
        raise RefineError(f"`{show(n)}` must be the right side of `x' == ...`")
    if isinstance(n, Bin):
        return Bin(n.op, desugar(n.a), desugar(n.b))
    if isinstance(n, Un):
        return Un(n.op, desugar(n.a))
    if isinstance(n, Tern):
        return Tern(desugar(n.cond), desugar(n.a), desugar(n.b))
    if isinstance(n, App):
        return App(n.fn, tuple(desugar(a) for a in n.args))
    if isinstance(n, Field):
        return Field(desugar(n.base), n.name, n.arrow)
    if isinstance(n, Index):
        return Index(desugar(n.base), desugar(n.index))
    return n


def desugar_ctor(n):
    if isinstance(n, Tern):
        return Tern(desugar(n.cond), desugar_ctor(n.a), desugar_ctor(n.b))
    return Ctor(n.name, tuple(desugar(a) for a in n.args))


def children(n) -> tuple:
    if isinstance(n, (Field, Un)):
        return (n.base,) if isinstance(n, Field) else (n.a,)
    if isinstance(n, Index):
        return (n.base, n.index)
    if isinstance(n, Bin):
        return (n.a, n.b)
    if isinstance(n, (App, Ctor)):
        return n.args
    if isinstance(n, Tern):
        return (n.cond, n.a, n.b)
    if isinstance(n, Slice):
        return (n.base, n.lo, n.hi)
    if isinstance(n, View):
        return (n.rust, n.base, n.lo, n.hi)
    return ()


def views(n) -> list:
    """The slice views of a relation."""
    return [x for x in nodes(n) if isinstance(x, View)]


def nodes(n):
    yield n
    for c in children(n):
        yield from nodes(c)


def is_rust(n) -> bool:
    """Whether a sub-term denotes (part of) a Rust value."""
    return any((isinstance(x, Name) and x.primed) or isinstance(x, (App, Path)) for x in nodes(n))


def primed_names(n) -> set:
    return {x.id for x in nodes(n) if isinstance(x, Name) and x.primed}


def mentions_cap(n) -> bool:
    return any(isinstance(x, App) and x.fn == "cap" for x in nodes(n))


# ------------------------------------------------------------------ Rust sorts

PTR = z3.DeclareSort("Ptr")
NULL = z3.Const("NULL", PTR)
# a C pointer into an array: its allocation and its offset in elements there. `&a[i]` and `p + k` are
# PADD(a, i) / PADD(p, k), one function for every C state (an address is computed from its base and
# offset, it is not a fact of the state; the memory's contents are); refine.py adds, for each PADD
# term, that it lies in its base's allocation at the base's offset plus k, and is the base for k = 0.
# Pointer difference `p - q` (pointers into one array) is POFF(p) - POFF(q).
PADD = z3.Function("padd", PTR, z3.IntSort(), PTR)
POFF = z3.Function("poff", PTR, z3.IntSort())
PBASE = z3.Function("pbase", PTR, PTR)


def padd_facts(r, b, k) -> list:
    """What r = PADD(b, k) means: the same allocation, k elements further, and b itself for k = 0."""
    return [PBASE(r) == PBASE(b), POFF(r) == POFF(b) + k, z3.Implies(k == 0, r == b)]


# C integer types a relation may cast to: (bits, signed)
_CAST_INT = {"char": (8, True), "signed char": (8, True), "unsigned char": (8, False), "int8_t": (8, True),
             "uint8_t": (8, False), "short": (16, True), "unsigned short": (16, False), "int16_t": (16, True),
             "uint16_t": (16, False), "int": (32, True), "signed": (32, True), "unsigned": (32, False),
             "unsigned int": (32, False), "int32_t": (32, True), "uint32_t": (32, False), "long": (64, True),
             "long long": (64, True), "unsigned long": (64, False), "unsigned long long": (64, False),
             "int64_t": (64, True), "uint64_t": (64, False), "size_t": (64, False), "ssize_t": (64, True),
             "ptrdiff_t": (64, True), "intptr_t": (64, True), "uintptr_t": (64, False), "bool": (1, False),
             "_Bool": (1, False)}
_TYPE_WORDS = {"unsigned", "signed", "char", "short", "int", "long", "float", "double", "_Bool", "bool",
               "void", "const", "struct"}
# a slice / Vec / string: its length, capacity and (not modelled) contents; a datatype, so that a
# value with any length and capacity exists (an uninterpreted sort would let z3 pick a universe
# without one, and "some Rust value exists" would fail spuriously). `origin` / `off`: where its
# elements live in C memory, for a slice view (`v' == a[lo..hi]`: origin a, off lo); unconstrained
# otherwise. Fields, not functions, so that "∃ Rust value" stays quantifier-free (exists_qf).
_seq = z3.Datatype("Seq")
_seq.declare("seq", ("len", z3.IntSort()), ("cap", z3.IntSort()), ("contents", z3.IntSort()),
             ("origin", PTR), ("off", z3.IntSort()))
SEQ = _seq.create()
LEN = SEQ.len
CAP = SEQ.cap
ORIGIN = SEQ.origin
OFF = SEQ.off


def elem(rw: str = ""):
    """Element k of a Rust sequence (the function refine.py also uses for slot sequences)."""
    return z3.Function(f"elem'{rw}", SEQ, z3.IntSort(), z3.IntSort())
_DT: dict = {}


@dataclass(frozen=True)
class RDesc:
    """The sort of a Rust value. kind: int | ptr | opt | res | enum | seq | unit | opaque."""
    kind: str
    name: str                      # unique sort name (datatype names derive from it)
    text: str = ""                 # the Rust type as written
    inner: "RDesc | None" = None   # opt: Some payload; res: Ok payload; ptr: the referent (refs to values)
    err: "RDesc | None" = None     # res: Err payload
    bounds: tuple | None = None    # int
    nonnull: bool = False          # ptr: a Rust reference/Box/Rc (never NULL)
    struct: str = ""               # ptr: the Rust struct it refers to
    variants: tuple = ()           # enum: ((variant, discriminant or None), ...)
    byte: bool = False             # int: u8/i8 (C char data are bytes)
    growable: bool = False         # seq: a Vec / String (len <= cap)

    @property
    def sort(self):
        if self.kind == "int":
            return z3.IntSort()
        if self.kind == "ptr":
            return PTR
        if self.kind == "seq":
            return SEQ
        if self.kind == "opaque":
            return z3.DeclareSort(self.name)
        return datatype(self)

    def ctor(self, i: int):
        return datatype(self).constructor(i)

    def is_(self, i: int, x):
        return datatype(self).recognizer(i)(x)

    def acc(self, i: int, x):
        return datatype(self).accessor(i, 0)(x)


def datatype(d: RDesc):
    if d.name in _DT:
        return _DT[d.name]
    dt = z3.Datatype(d.name)
    if d.kind == "opt":
        dt.declare(f"{d.name}.None")
        dt.declare(f"{d.name}.Some", (f"{d.name}.val", d.inner.sort))
    elif d.kind == "res":
        dt.declare(f"{d.name}.Ok", (f"{d.name}.ok", d.inner.sort))
        dt.declare(f"{d.name}.Err", (f"{d.name}.err", d.err.sort))
    elif d.kind == "enum":
        for v, _ in d.variants:
            dt.declare(f"{d.text}::{v}")
    elif d.kind == "unit":
        dt.declare("()")
    else:
        raise RefineError(f"no datatype for {d.kind}")
    _DT[d.name] = dt.create()
    return _DT[d.name]


INT_DESC = RDesc("int", "Int", "integer")


def _split_args(s: str) -> list:
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch in "(<[":
            depth += 1
        elif ch in ")>]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def parse_ty(text: str) -> tuple:
    """A Rust type as nested tuples: ("ref", mut, T) | ("raw", mut, T) | ("slice", T) |
    ("array", T, n) | ("tuple", [T]) | ("path", name, [T])."""
    s = re.sub(r"'\w+\s*", "", text.strip())          # lifetimes
    if s.startswith("&"):
        rest = s[1:].lstrip()
        mut = rest.startswith("mut ") or rest == "mut"
        return ("ref", mut, parse_ty(rest[3:] if mut else rest))
    if s.startswith("*const ") or s.startswith("*mut "):
        mut = s.startswith("*mut ")
        return ("raw", mut, parse_ty(s[len("*mut "):] if mut else s[len("*const "):]))
    if s.startswith("[") and s.endswith("]"):
        inner = _split_args(s[1:-1].replace(";", ",", 1)) if ";" in s else [s[1:-1]]
        if len(inner) == 2:
            return ("array", parse_ty(inner[0]), inner[1])
        return ("slice", parse_ty(inner[0]))
    if s.startswith("(") and s.endswith(")"):
        items = _split_args(s[1:-1])
        return ("tuple", [parse_ty(i) for i in items])
    m = re.match(r"^([A-Za-z_][\w:]*)\s*(?:<(.*)>)?$", s)
    if not m:
        return ("path", s, [])
    name = m.group(1).split("::")[-1]
    args = [parse_ty(a) for a in _split_args(m.group(2))] if m.group(2) else []
    return ("path", name, args)


_WRAPPERS = {"Box", "Rc", "Arc", "Weak", "RefCell", "Cell", "Mutex", "RwLock", "UnsafeCell", "NonNull"}
_SEQS = {"Vec", "String", "str", "VecDeque", "CString", "CStr", "OsString"}
_SCALARS = {"bool", "char", "usize", "isize"} | {f"{s}{b}" for s in "iu" for b in (8, 16, 32, 64, 128)}


class RustSorts:
    """The sorts of the Rust types of one proposal. `enums`: name -> ((variant, discriminant), ...);
    `structs`: names of Rust structs (migrated C structs)."""

    def __init__(self, enums: dict | None = None, structs: set | None = None):
        self.enums = enums or {}
        self.structs = set(structs or ())

    def of(self, text: str) -> RDesc:
        return self._of(parse_ty(text), text.strip())

    def _of(self, t: tuple, text: str) -> RDesc:
        wrapped, raw = False, False
        while True:                       # peel references and smart pointers
            if t[0] in ("ref", "raw"):
                wrapped, raw = True, raw or t[0] == "raw"
                t = t[2]
            elif t[0] == "path" and t[1] in _WRAPPERS and len(t[2]) == 1:
                wrapped = True
                t = t[2][0]
            else:
                break
        if t[0] in ("slice", "array") or (t[0] == "path" and t[1] in _SEQS):
            elem = None
            et = t[1] if t[0] in ("slice", "array") else (t[2][0] if t[2] else None)
            if t[0] == "path" and t[1] in ("String", "str", "CString", "CStr", "OsString"):
                et = ("path", "u8", [])
            if et is not None and et[0] == "path" and et[1] in _SCALARS and not et[2]:
                elem = RDesc("int", "Int", et[1], bounds=RComp(et[1]).bounds, byte=et[1] in ("u8", "i8"))
            return RDesc("seq", "Seq", text, inner=elem,
                         growable=t[0] == "path" and t[1] in ("Vec", "String", "VecDeque", "OsString"))
        if t[0] == "tuple" and not t[1]:
            inner = RDesc("unit", "Unit", "()")
        elif t[0] == "tuple":
            raise RefineError(f"tuple type {text} is not modelled by the refinement logic")
        elif t[0] == "path" and t[1] in _SCALARS and not t[2]:
            b = RComp(t[1]).bounds
            inner = RDesc("int", "Int", t[1], bounds=b, byte=t[1] in ("u8", "i8"))
        elif t[0] == "path" and t[1] == "Option" and len(t[2]) == 1:
            p = self._of(t[2][0], "")
            inner = RDesc("opt", f"Opt_{p.name}", text if not wrapped else "", inner=p)
        elif t[0] == "path" and t[1] == "Result" and len(t[2]) in (1, 2):
            a = self._of(t[2][0], "")
            e = self._of(t[2][1], "") if len(t[2]) == 2 else RDesc("unit", "Unit", "()")
            inner = RDesc("res", f"Res_{a.name}_{e.name}", "", inner=a, err=e)
        elif t[0] == "path" and t[1] in self.enums and not t[2]:
            inner = RDesc("enum", f"E_{t[1]}", t[1], variants=tuple(self.enums[t[1]]))
        elif t[0] == "path" and (t[1] in self.structs or (not t[2] and t[1][:1].isupper())):
            # a migrated struct (or any other named type): a value is identified with its object
            return RDesc("ptr", "Ptr", text, nonnull=not raw, struct=t[1])
        elif t[0] == "path" and t[1] in ("c_void", "c_char"):
            return RDesc("ptr", "Ptr", text, nonnull=False)
        else:
            return RDesc("opaque", "Opaque_" + re.sub(r"\W", "_", str(t)), text)
        if wrapped:
            # a reference to a value (`&mut usize`, `&mut Option<T>`): the C pointer to its place
            return RDesc("ptr", "Ptr", text, nonnull=not raw, inner=inner)
        return inner if inner.text or inner.kind in ("unit",) else RDesc(**{**inner.__dict__, "text": text})


def axioms(d: RDesc, x):
    """What every Rust value of sort `d` satisfies (ranges, references are not NULL, lengths ≥ 0)."""
    if d.kind == "int" and d.bounds:
        return z3.And(d.bounds[0] <= x, x <= d.bounds[1])
    if d.kind == "ptr" and d.nonnull:
        return x != NULL
    if d.kind == "opt":
        return z3.Implies(d.is_(1, x), axioms(d.inner, d.acc(1, x)))
    if d.kind == "res":
        return z3.And(z3.Implies(d.is_(0, x), axioms(d.inner, d.acc(0, x))),
                      z3.Implies(d.is_(1, x), axioms(d.err, d.acc(1, x))))
    if d.kind == "seq":
        return z3.And(LEN(x) >= 0, CAP(x) >= 0)
    return z3.BoolVal(True)


def rust_invariant(d: RDesc, x):
    """The Rust type's own constraints beyond `axioms` (used by the totality check only: stores may
    break them transiently): a Vec / String has len <= cap."""
    if d.kind == "seq" and d.growable:
        return LEN(x) <= CAP(x)
    if d.kind == "opt":
        return z3.Implies(d.is_(1, x), rust_invariant(d.inner, d.acc(1, x)))
    if d.kind == "ptr" and d.inner is not None and d.inner.kind == "seq":
        return z3.BoolVal(True)
    return z3.BoolVal(True)


def differ(d: RDesc, a, b, cap: bool = False):
    """The two Rust values are observably different (for `Seq`: their lengths, and capacities if
    `cap`; the contents are not modelled)."""
    if d.kind == "opt":
        return z3.Or(d.is_(0, a) != d.is_(0, b),
                     z3.And(d.is_(1, a), d.is_(1, b), differ(d.inner, d.acc(1, a), d.acc(1, b), cap)))
    if d.kind == "res":
        return z3.Or(d.is_(0, a) != d.is_(0, b),
                     z3.And(d.is_(0, a), d.is_(0, b), differ(d.inner, d.acc(0, a), d.acc(0, b), cap)),
                     z3.And(d.is_(1, a), d.is_(1, b), differ(d.err, d.acc(1, a), d.acc(1, b), cap)))
    if d.kind == "seq":
        return z3.Or(LEN(a) != LEN(b), CAP(a) != CAP(b)) if cap else LEN(a) != LEN(b)
    return a != b


def discr(d: RDesc, x):
    if not all(v is not None for _, v in d.variants):
        raise RefineError(f"enum {d.text} has no discriminants (give them under \"enums\")")
    e = z3.IntVal(d.variants[-1][1])
    for i in range(len(d.variants) - 2, -1, -1):
        e = z3.If(d.is_(i, x), d.variants[i][1], e)
    return e


def identity(d: RDesc, c, csort: str, cbyte_signed: bool | None = None):
    """The default relation (no relation given) between a C value `c` (sort "int"/"ptr") and the
    Rust value of sort `d`, as a function of the Rust value; None if there is no default."""
    if csort == "int":
        if d.kind == "int":
            if d.byte and cbyte_signed is not None:
                lo, hi = d.bounds
                return lambda r: r == z3.If(c < lo, c + 256, z3.If(c > hi, c - 256, c))
            return lambda r: r == c
        if d.kind == "enum" and all(v is not None for _, v in d.variants):
            return lambda r: discr(d, r) == c
        return None
    if csort == "ptr":
        if d.kind == "ptr":
            return lambda r: r == c
        if d.kind == "opt" and d.inner.kind == "ptr":
            return lambda r: z3.And(d.is_(0, r) == (c == NULL), z3.Implies(d.is_(1, r), d.acc(1, r) == c))
        if d.kind == "opt" and d.inner.kind == "seq":
            return lambda r: d.is_(0, r) == (c == NULL)
        if d.kind == "seq":
            return lambda r: z3.BoolVal(True)
        return None
    return None


# ------------------------------------------------------------------ encoding


class Env:
    """What the encoder needs from its caller (refine.py implements it per relation instance)."""

    def c_node(self, node):            # a C-side sub-term -> (z3 term, "int" | "ptr")
        raise NotImplementedError

    def rust_name(self, name: str):    # x' -> (z3 term, RDesc)
        raise NotImplementedError

    def rust_field(self, x, d: RDesc, name: str):   # x'.f -> (z3 term, RDesc)
        raise NotImplementedError

    def const(self, name: str):        # an enum constant / macro -> int or None
        return BUILTIN_CONSTS.get(name)

    def enum_variant(self, enum: str, variant: str):   # Enum::V -> (z3 term, RDesc)
        raise NotImplementedError

    def c_addr(self, node):            # &place -> z3 Ptr term
        raise RefineError("& (address of a C place) is not supported here")

    def ptr_diff(self, p, q):          # p - q in elements -> z3 Int term
        return POFF(p) - POFF(q)


def _norm(e, k):
    """Kinds: "bool" | "int" | "ptr" | RDesc (non-scalar Rust values)."""
    if isinstance(k, RDesc):
        if k.kind == "int":
            return e, "int"
        if k.kind == "ptr":
            return e, "ptr"
    return e, k


def _as_bool(e, k, text):
    if k == "bool":
        return e
    if k == "int":
        return e != 0
    if k == "ptr":
        return e != NULL
    raise RefineError(f"`{text}` is not a condition")


def _as_int(e, k, text):
    if k == "int":
        return e
    if k == "bool":
        return z3.If(e, 1, 0)
    raise RefineError(f"`{text}` is not an integer")


def encode(node, env: Env):
    """ψ (or a sub-term) as z3: (term, kind). A pointer difference `p - q` is defined only for two
    pointers into one array, so a relation using one also says that (conjoined to the formula: a
    relation holds of a state only if its differences are defined there). A pointer with an offset
    (`B + k`) is kept as (B, k): comparing it with a pointer is an equation on allocation and offset
    (`p == B + k`: same allocation, offset(p) = offset(B) + k), so no fact about a PADD term whose
    offset is a Rust value being solved for is needed."""
    defined: list = []
    offsets: dict = {}                                  # id of a PADD term built here -> (base, k)

    def based(x):
        return offsets.get(x.get_id(), (x, z3.IntVal(0)))

    def go(n):
        if isinstance(n, Num):
            return z3.IntVal(n.value), "int"
        if isinstance(n, NullC):
            return NULL, "ptr"
        if isinstance(n, BoolC):
            return z3.BoolVal(n.value), "bool"
        if isinstance(n, Path):
            return _norm(*env.enum_variant(n.enum, n.variant))
        if isinstance(n, Name) and n.primed:
            return _norm(*env.rust_name(n.id))
        if isinstance(n, Name):
            v = env.const(n.id)
            if v is not None:
                return z3.IntVal(v), "int"
            return env.c_node(n)
        if isinstance(n, Field) and is_rust(n.base):
            x, d = go_raw(n.base)
            if not isinstance(d, RDesc):
                raise RefineError(f"`{show(n)}`: `{show(n.base)}` is not a Rust struct")
            return _norm(*env.rust_field(x, d, n.name))
        if isinstance(n, (Field, Index)) or (isinstance(n, Un) and n.op == "*"):
            if is_rust(n):
                raise RefineError(f"`{show(n)}` mixes Rust values into a C place")
            return env.c_node(n)
        if isinstance(n, App):
            return app(n)
        if isinstance(n, View):
            x, d = go_raw(n.rust)
            if not isinstance(d, RDesc) or d.kind != "seq":
                raise RefineError(f"`{show(n)}`: {show(n.rust)} is not a slice, Vec or string")
            b, kb = go(n.base)
            if kb != "ptr":
                raise RefineError(f"`{show(n)}`: {show(n.base)} is not a C pointer")
            lo = _as_int(*go(n.lo), show(n.lo))
            hi = _as_int(*go(n.hi), show(n.hi))
            return z3.And(LEN(x) == hi - lo, ORIGIN(x) == b, OFF(x) == lo), "bool"
        if isinstance(n, Slice):
            raise RefineError(f"`{show(n)}` may only appear as `v' == a[lo..hi]`")
        if isinstance(n, Un) and n.op == "&":
            if is_rust(n.a):
                raise RefineError(f"`{show(n)}`: & takes the address of a C place (a[i], p->f, x)")
            return env.c_addr(n.a), "ptr"
        if isinstance(n, Un) and n.op.startswith("("):
            return cast(n)
        if isinstance(n, Un):
            e, k = go(n.a)
            if n.op == "!":
                return z3.Not(_as_bool(e, k, show(n.a))), "bool"
            if n.op == "-":
                return -_as_int(e, k, show(n.a)), "int"
        if isinstance(n, Bin):
            return binop(n)
        if isinstance(n, Tern):
            c = _as_bool(*go(n.cond), show(n.cond))
            a, ka = go(n.a)
            b, kb = go(n.b)
            if {ka, kb} <= {"int", "bool"} and ka != kb:
                a, b, ka = _as_int(a, ka, show(n.a)), _as_int(b, kb, show(n.b)), "int"
            if a.sort() != b.sort():
                raise RefineError(f"`{show(n)}`: the two branches have different sorts")
            return z3.If(c, a, b), ka
        raise RefineError(f"unsupported term `{show(n)}`")

    def go_raw(n):
        """Like go, but keep the RDesc of a Rust value (for fields and functions)."""
        if isinstance(n, Name) and n.primed:
            return env.rust_name(n.id)
        if isinstance(n, Field) and is_rust(n.base):
            x, d = go_raw(n.base)
            return env.rust_field(x, d, n.name)
        if isinstance(n, App) and n.fn in ("some", "ok", "err", "variant"):
            return app(n, raw=True)
        return go(n)

    def app(n, raw=False):
        if len(n.args) != 1:
            raise RefineError(f"{n.fn}(..) takes one Rust value")
        x, d = go_raw(n.args[0])
        if not isinstance(d, RDesc):
            raise RefineError(f"{n.fn}({show(n.args[0])}): not a Rust value")
        fn = n.fn
        if d.kind == "ptr" and d.inner is not None and fn != "len" and fn != "cap":
            raise RefineError(f"{fn}({show(n.args[0])}): {d.text} is a reference; relate the value it refers to")
        if fn in ("none", "is_none", "is_some", "some"):
            if d.kind != "opt":
                raise RefineError(f"{fn}({show(n.args[0])}): {d.text or d.kind} is not an Option")
            if fn == "some":
                r = (d.acc(1, x), d.inner)
                return r if raw else _norm(*r)
            return (d.is_(0, x) if fn in ("none", "is_none") else d.is_(1, x)), "bool"
        if fn in ("ok", "err", "is_ok", "is_err"):
            if d.kind != "res":
                raise RefineError(f"{fn}({show(n.args[0])}): {d.text or d.kind} is not a Result")
            if fn == "is_ok":
                return d.is_(0, x), "bool"
            if fn == "is_err":
                return d.is_(1, x), "bool"
            r = (d.acc(0, x), d.inner) if fn == "ok" else (d.acc(1, x), d.err)
            return r if raw else _norm(*r)
        if fn in ("len", "cap"):
            if d.kind != "seq":
                raise RefineError(f"{fn}({show(n.args[0])}): {d.text or d.kind} is not a slice, Vec or string")
            return (LEN(x) if fn == "len" else CAP(x)), "int"
        if fn == "variant":
            if d.kind != "enum":
                raise RefineError(f"variant({show(n.args[0])}): {d.text or d.kind} is not an enum")
            return (x, d) if raw else (x, d)
        if fn == "discr":
            if d.kind != "enum":
                raise RefineError(f"discr({show(n.args[0])}): {d.text or d.kind} is not an enum")
            return discr(d, x), "int"
        raise RefineError(f"unknown function {fn}")

    def offset_ptr(p, k):
        """`p + k` in a relation: (base of p, its offset + k), as a PADD term the comparisons read back."""
        bp, op_ = based(p)
        r = PADD(bp, op_ + k)
        offsets[r.get_id()] = (bp, op_ + k)
        return r

    def cast(n):
        """`(T) e`: to a C integer type, C's conversion (wrap to T's range; to bool, `!= 0`); to a
        pointer type, the same pointer (only the C type changes)."""
        ty = n.op[1:-1].strip()
        e, k = go(n.a)
        if ty.endswith("*"):
            if k != "ptr":
                raise RefineError(f"`{show(n)}`: a pointer cast of a value that is not a C pointer")
            return e, "ptr"
        ty = " ".join(w for w in ty.split() if w != "const")
        if ty not in _CAST_INT:
            raise RefineError(f"`{show(n)}`: a cast to {ty} (only C integer and pointer types)")
        bits, signed = _CAST_INT[ty]
        x = _as_int(e, k, show(n.a)) if k != "ptr" else None
        if x is None:
            raise RefineError(f"`{show(n)}`: an integer cast of a pointer")
        if bits == 1:
            return z3.If(x != 0, 1, 0), "int"
        m = 2 ** bits
        v = x % m                                       # z3's % is the Euclidean remainder: 0 <= v < m
        return (z3.If(v >= m // 2, v - m, v) if signed else v), "int"

    def binop(n):
        op = n.op
        if op in ("&&", "||", "=>", "<=>"):
            a = _as_bool(*go(n.a), show(n.a))
            b = _as_bool(*go(n.b), show(n.b))
            return {"&&": z3.And, "||": z3.Or, "=>": z3.Implies}.get(op, lambda x, y: x == y)(a, b), "bool"
        a, ka = go(n.a)
        b, kb = go(n.b)
        ap = _config().array_pointers                  # (off: none of the pointer forms below)
        if ap and op == "-" and ka == "ptr" and kb == "ptr":
            defined.append(PBASE(a) == PBASE(b))       # only for two pointers into one array
            return env.ptr_diff(a, b), "int"            # elements between them
        if ap and op in ("+", "-") and ka == "ptr" and kb in ("int", "bool"):
            k = _as_int(b, kb, show(n.b))
            return offset_ptr(a, k if op == "+" else -k), "ptr"
        if ap and op == "+" and kb == "ptr" and ka in ("int", "bool"):
            return offset_ptr(b, _as_int(a, ka, show(n.a))), "ptr"
        if ap and op in ("==", "!=") and ka == "ptr" and kb == "ptr" and (a.get_id() in offsets or b.get_id() in offsets):
            (ba, oa), (bb, ob) = based(a), based(b)
            eq = z3.And(PBASE(ba) == PBASE(bb), POFF(ba) + oa == POFF(bb) + ob)
            return (eq if op == "==" else z3.Not(eq)), "bool"
        if op in ("+", "-", "*", "/", "%"):
            a, b = _as_int(a, ka, show(n.a)), _as_int(b, kb, show(n.b))
            return {"+": a + b, "-": a - b, "*": a * b, "/": a / b, "%": a % b}[op], "int"
        # comparisons
        if ka == "ptr" and kb == "int" and isinstance(n.b, Num) and n.b.value == 0:
            b, kb = NULL, "ptr"
        if kb == "ptr" and ka == "int" and isinstance(n.a, Num) and n.a.value == 0:
            a, ka = NULL, "ptr"
        if {ka, kb} <= {"int", "bool"} and ka != kb:
            a, b = _as_int(a, ka, show(n.a)), _as_int(b, kb, show(n.b))
            ka = kb = "int"
        if ka != kb and not (isinstance(ka, RDesc) and isinstance(kb, RDesc) and a.sort() == b.sort()):
            raise RefineError(f"`{show(n)}` compares values of different sorts "
                              f"({_kname(ka)} and {_kname(kb)})")
        if op in ("==", "!="):
            return (a == b) if op == "==" else (a != b), "bool"
        if ka != "int":
            raise RefineError(f"`{show(n)}`: only integers are ordered")
        return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op], "bool"

    e, k = go(node)
    if defined and k == "bool":
        e = z3.And(e, *defined)
    return e, k


def _kname(k) -> str:
    return k.text or k.kind if isinstance(k, RDesc) else k


def formula(node, env: Env):
    e, k = encode(node, env)
    return _as_bool(e, k, show(node))


# ------------------------------------------------------------------ ∃ Rust value, without quantifiers

_FRESH = [0]


def _fresh(prefix, sort):
    _FRESH[0] += 1
    return z3.Const(f"{prefix}!{_FRESH[0]}", sort)


def _cases(d: RDesc):
    """Every shape of a Rust value of sort d: (value, int variables, pointer variables, others)."""
    if d.kind == "int":
        v = _fresh("ei", z3.IntSort())
        return [(v, [v], [], [])]
    if d.kind == "ptr":
        v = _fresh("ep", PTR)
        return [(v, [], [v], [])]
    if d.kind == "seq":
        l, c, x, off = (_fresh(n, z3.IntSort()) for n in ("elen", "ecap", "edata", "eoff"))
        o = _fresh("eorig", PTR)
        return [(SEQ.seq(l, c, x, o, off), [l, c, x, off], [o], [])]
    if d.kind == "opt":
        return [(d.ctor(0)(), [], [], [])] + [(d.ctor(1)(w), i, p, o) for w, i, p, o in _cases(d.inner)]
    if d.kind == "res":
        return [(d.ctor(0)(w), i, p, o) for w, i, p, o in _cases(d.inner)] + \
               [(d.ctor(1)(w), i, p, o) for w, i, p, o in _cases(d.err)]
    if d.kind == "enum":
        return [(d.ctor(i)(), [], [], []) for i in range(len(d.variants))]
    if d.kind == "unit":
        return [(d.ctor(0)(), [], [], [])]
    v = _fresh("eo", d.sort)
    return [(v, [], [], [v])]


def _contains(e, vs) -> bool:
    ids = {v.get_id() for v in vs}
    todo, seen = [e], set()
    while todo:
        x = todo.pop()
        if x.get_id() in ids:
            return True
        if x.get_id() in seen:
            continue
        seen.add(x.get_id())
        todo += x.children()
    return False


def _ptr_terms(e, vs) -> list:
    out, seen, todo = [], set(), [e]
    while todo:
        x = todo.pop()
        if x.get_id() in seen:
            continue
        seen.add(x.get_id())
        if x.sort() == PTR and not _contains(x, vs):
            out.append(x)
            continue
        todo += x.children()
    return out


def _abstract(e, vs, table):
    """Replace every maximal sub-term without the variables `vs` by a constant (for qe)."""
    if not _contains(e, vs):
        if z3.is_int_value(e) or z3.is_true(e) or z3.is_false(e):
            return e
        k = e.get_id()
        if k not in table:
            table[k] = (_fresh("ab", e.sort()), e)
        return table[k][0]
    if z3.is_const(e) or not e.children():
        return e
    return e.decl()(*[_abstract(c, vs, table) for c in e.children()])


def exists_qf(d: RDesc, f):
    """∃w:d. f(w) as (quantifier-free formula, side facts). Integer components are eliminated by
    z3's qe after abstracting the C-state terms; a pointer component p is eliminated by trying every
    pointer term of f and one fresh pointer distinct from all of them (exact when p is only compared
    for equality, which is all relations do with a Rust reference). Falls back to an explicit ∃."""
    out, side = [], []
    for w, ivs, pvs, ovs in _cases(d):
        body = z3.simplify(f(w))
        for p in pvs:
            if not _contains(body, [p]):
                continue                    # e.g. a Seq's origin when no view mentions it
            terms = [t for t in _ptr_terms(body, [p]) if not t.eq(p)]
            uniq = []
            for t in terms + [NULL]:
                if not any(t.eq(u) for u in uniq):
                    uniq.append(t)
            q = _fresh("fresh", PTR)
            side.append(z3.And(*[q != t for t in uniq]))
            body = z3.Or(*[z3.substitute(body, (p, t)) for t in uniq + [q]])
        if ivs:
            table = {}
            ab = _abstract(body, ivs, table)
            try:
                g = z3.Goal()
                g.add(z3.Exists(ivs, ab))
                r = z3.Tactic("qe")(g)
                parts = [z3.And(*sub) if len(sub) else z3.BoolVal(True) for sub in r]
                qf = z3.Or(*parts) if parts else z3.BoolVal(False)
                if z3.is_quantifier(qf) or any(z3.is_quantifier(x) for x in _subterms(qf)):
                    raise z3.Z3Exception("qe left a quantifier")
                body = z3.substitute(qf, *[(c, orig) for c, orig in table.values()]) if table else qf
            except z3.Z3Exception:
                body = z3.Exists(ivs, body)
        if ovs:
            body = z3.Exists(ovs, body)
        out.append(body)
    return (z3.Or(*out) if out else z3.BoolVal(False)), side


def _subterms(e):
    todo, seen = [e], set()
    while todo:
        x = todo.pop()
        if x.get_id() in seen:
            continue
        seen.add(x.get_id())
        yield x
        if not z3.is_quantifier(x):
            todo += x.children()

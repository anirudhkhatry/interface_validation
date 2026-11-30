"""The relation syntax (docs/mtypes_notes/design-refinements.md §2) as the type layer reads it: the
parser and AST of a representation relation ψ(c, r), and `type_layer_doc`, which decides from a
proposal's relations what the type layer checks (a relation in this syntax that only the refinement
layer could decide leaves its slot's flows unchecked: counted as opaque; see rules._Rules.add).

    relation ψ ::= atom | ψ && ψ | ψ || ψ | !ψ | ψ => ψ | ψ <=> ψ | (ψ) | true | false
    atom       ::= term op term                                   op ∈ == != < <= > >=
                 | none(x') | is_none(x') | is_some(x') | is_ok(x') | is_err(x')
                 | x' == cterm[lo..hi]                             (the slice view)
    term       ::= cterm | rterm | term (+|-|*|/|%) term | -term | (C type) term | &cterm
    cterm      ::= C name | cterm->f | cterm.f | *cterm | cterm[k] | NULL | enum constant | integer
    rterm      ::= x' | some(x') | ok(x') | err(x') | len(x') | cap(x') | variant(x') | discr(x')
                 | x'.f | Enum::Variant

`x'` is the Rust value of the slot named x (the prime marks the Rust side). A relation on a scalar
slot that is not in this form is read by core.relation_formula (it defines the slot's value set).
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass

from .csem import TYPE_WORDS
from ..core import group_members


class RelationError(Exception):
    """A relation not in the relation syntax."""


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
            raise RelationError(f"cannot parse relation `{self.text}`: expected `{op}` at token {self.i + 1}")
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
        if self.is_op("!", "-", "*", "&"):
            op = self.take()[1]
            return Un(op, self.un())
        if self.is_op("("):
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
        ok = bool(ids) and all(w in TYPE_WORDS or w.endswith("_t") for w in ids if w != "struct") \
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
                    raise RelationError(f"cannot parse relation `{self.text}`: a field name must follow")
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
                    raise RelationError(f"cannot parse relation `{self.text}`: a variant must follow `::`")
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
        raise RelationError(f"cannot parse relation `{self.text}`: unexpected `{t[1] if len(t) > 1 else 'end'}`")


_PARSED: dict = {}


def parse(text: str):
    """The relation as an AST (cached)."""
    key = text
    if key not in _PARSED:
        p = _Parser(text)
        if not p.toks:
            raise RelationError("empty relation")
        e = p.iff()
        if p.peek()[0] != "eof":
            raise RelationError(f"cannot parse relation `{text}`: unexpected `{p.peek()[1]}`")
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
            raise RelationError(f"`{show(n)}`: a C slice a[lo..hi] may only be compared with a Rust "
                              f"sequence: `v' == a[lo..hi]`")
        return View(desugar(x), desugar(sl.base), desugar(sl.lo), desugar(sl.hi))
    if isinstance(n, Slice):
        raise RelationError(f"`{show(n)}`: a C slice a[lo..hi] may only appear as `v' == a[lo..hi]`")
    if isinstance(n, Bin) and n.op in ("==", "!=") and (_is_ctor_form(n.b) or _is_ctor_form(n.a)):
        x, rhs = (n.a, n.b) if _is_ctor_form(n.b) else (n.b, n.a)
        if not (is_rust(x) and not _is_ctor_form(x)):
            raise RelationError(f"`{show(n)}`: None/Some/Ok/Err may only be compared with a Rust value")
        f = _eq_ctor(desugar(x), desugar_ctor(rhs))
        return f if n.op == "==" else Un("!", f)
    if isinstance(n, Ctor):
        raise RelationError(f"`{show(n)}` must be the right side of `x' == ...`")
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


def view_len_of(key: str, v) -> tuple | None:
    """(pointer, length) of a two-member group `"(a, n)": {"type": T, "relation": "... v' == a[0..n]
    ..."}`: the type layer can see it as `"a": T, "n": {"len_of": "a"}` (design-sequences.md §2.4).
    None for any other group (it is left to its relation)."""
    members = group_members(key) or ()
    if len(members) != 2 or not isinstance(v, dict) or not v.get("type") or not v.get("relation"):
        return None
    try:
        vs = views(parse(v["relation"]))
    except RelationError:
        return None
    if len(vs) != 1:
        return None
    x = vs[0]
    if not (isinstance(x.base, Name) and isinstance(x.hi, Name) and isinstance(x.lo, Num)
            and x.lo.value == 0 and {x.base.id, x.hi.id} == set(members) and x.base.id != x.hi.id):
        return None
    return x.base.id, x.hi.id


def type_layer_doc(doc: dict) -> tuple:
    """(doc for the type layer, notes): slot entries whose relation is in the relation syntax keep
    only their `type` (today's core.relation_formula cannot parse it and raises; struct field entries
    likewise), struct `relations`
    / `invariant` / `context` and `enums` are left (the type layer ignores them). A (pointer, length)
    group with a slice view becomes the type layer's `len_of` form (`view_len_of`); other parameter
    groups are removed (listed in the notes: the type layer has no general group form)."""
    out, notes = copy.deepcopy(doc), []

    def strip(v, where):
        if isinstance(v, dict) and "relation" in v and "type" in v:
            try:
                ast = parse(v["relation"])
            except RelationError:
                return v
            # indexing, slice views (`a[k]`, `v' == a[0..n]`), address-of and casts (`&a[i]`,
            # `(unsigned char) c`) are not read by core.relation_formula
            if any(isinstance(n, (App, Path, View, Index)) or isinstance(n, Un)
                   and (n.op == "&" or n.op.startswith("(")) for n in nodes(ast)) or "<=>" in v["relation"] \
                    or "=>" in v["relation"]:
                notes.append(f"{where}: relation left to the refinement layer")
                return v["type"]
        return v

    for f, e in (out.get("functions") or {}).items():
        params = e.get("params") or {}
        for k in list(params):
            if group_members(k) is not None:
                pl = view_len_of(k, params[k])
                if pl is not None:
                    p, n = pl
                    params[p] = params[k]["type"]
                    params[n] = {"len_of": p}
                    notes.append(f"{f}: group {k} checked by the type layer as {p}: "
                                 f"{params[k]['type']}, {n}: len_of {p}")
                else:
                    notes.append(f"{f}: group {k} removed (the type layer has no group form)")
                del params[k]
            else:
                params[k] = strip(params[k], f"{f}.{k}")
        if "ret" in e:
            e["ret"] = strip(e["ret"], f"{f}.ret")
        for k, v in list((e.get("locals") or {}).items()):
            e["locals"][k] = strip(v, f"{f}.{k}")
    for key, st in (out.get("structs") or {}).items():
        fields = st.get("fields") if isinstance(st, dict) else None
        for k, v in list((fields or {}).items()):
            v = strip(v, f"struct {key}.{k}")
            # (a tuple with named components, `(x: i32, y: i32)`, is the type layer's own relation form:
            # it needs its relation there and keeps it)
            if isinstance(v, dict) and isinstance(v.get("relation"), str) and isinstance(v.get("type"), str) \
                    and not v["type"].strip().startswith("("):
                # a field relation that names other fields of the struct (`idxptr' == idxptr - idxpool`):
                # every field of the object is in scope, as in "relations"
                try:
                    others = {n.id for n in nodes(parse(v["relation"]))
                              if isinstance(n, Name) and not n.primed and n.id != k}
                except RelationError:
                    others = set()
                if others:
                    notes.append(f"struct {key}.{k}: relation names other fields; left to the refinement layer")
                    v = v["type"]
            fields[k] = v
    return out, notes

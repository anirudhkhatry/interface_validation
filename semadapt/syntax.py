"""Textual syntax for contracts: a printer and a parser with a guaranteed round trip.

This is the format LLM proposals are written in and the migration state is stored in.

Terms           Var `x`   Const `3`, `-1`   `Return`   `None`   `()`   `true`
                `*e`  `e.f`  `e.0`  `(e as usize)`  `a + b`  `a - b`  `(a, b)`
                `Name(args...)` for Slice, SliceMut, Prefix, VecView, Offset, Range, OptionIf,
                ResultIf, Closure, Pre, Post, Some, Ok, Err, If, NonNull, ValidRegion,
                ValidCapacity, Frame, Disjoint
                `Person { age: r.age, name: r.name }`        struct literal
Predicates      `a == b`  `a != b`  `<`  `<=`  `>`  `>=`  `p && q`  `p || q`  `!(p)`
                `p => q` (right-associative, lowest precedence)
Types           i8..i64, u8..u64, usize, isize, bool, (), &T, &mut T, &[T], &mut [T],
                Vec<T>, Option<T>, Result<T, E>, Range<T>, (T, U), impl FnMut(T) -> U, Name
"""
from __future__ import annotations

import re

from . import dsl
from .types import (RBool, RClosure, RInt, ROption, RRange, RRef, RResult, RSlice, RTuple, RUnit,
                    RVec, TAny, Type)


class SyntaxError_(Exception):
    pass


# ------------------------------------------------------------------ printer

_PREC = {"=>": 1, "||": 2, "&&": 3, "cmp": 4, "+-": 5, "as": 6, "unary": 7, "post": 8}


def print_type(t: Type) -> str:
    return str(t)


def print_term(t, ctx: int = 0) -> str:
    """Print `t`; parenthesize when its precedence is below the context's."""
    s, p = _print(t)
    return f"({s})" if p < ctx else s


def _print(t):
    P = _PREC
    if isinstance(t, dsl.Var):
        return t.name, 9
    if isinstance(t, dsl.Const):
        return str(t.value), (9 if t.value >= 0 else P["unary"])
    if isinstance(t, dsl.Return):
        return "Return", 9
    if isinstance(t, dsl.NoneT):
        return "None", 9
    if isinstance(t, dsl.Unit):
        return "()", 9
    if isinstance(t, dsl.TrueP):
        return "true", 9
    if isinstance(t, dsl.Deref):
        return "*" + print_term(t.e, P["unary"]), P["unary"]
    if isinstance(t, dsl.Field):
        return f"{print_term(t.e, P['post'])}.{t.index}", P["post"]
    if isinstance(t, dsl.Cast):
        return f"{print_term(t.e, P['as'])} as {print_type(t.ty)}", P["as"]
    if isinstance(t, dsl.Arith):
        return f"{print_term(t.a, P['+-'])} {t.op} {print_term(t.b, P['+-'] + 1)}", P["+-"]
    if isinstance(t, dsl.Cmp):
        return f"{print_term(t.a, P['cmp'] + 1)} {t.op} {print_term(t.b, P['cmp'] + 1)}", P["cmp"]
    if isinstance(t, dsl.And):
        if not t.ps:
            return "true", 9
        return " && ".join(print_term(q, P["&&"] + 1) for q in t.ps), P["&&"]
    if isinstance(t, dsl.Or):
        return " || ".join(print_term(q, P["||"] + 1) for q in t.ps), P["||"]
    if isinstance(t, dsl.Not):
        return f"!({print_term(t.p)})", 9
    if isinstance(t, dsl.Implies):
        return f"{print_term(t.a, P['=>'] + 1)} => {print_term(t.b, P['=>'])}", P["=>"]
    if isinstance(t, dsl.Tuple):
        inner = ", ".join(print_term(i) for i in t.items)
        return f"({inner},)" if len(t.items) == 1 else f"({inner})", 9
    if type(t).__name__ == "StructLit":
        fields = ", ".join(f"{f}: {print_term(e)}" for f, e in t.fields)
        return f"{t.name} {{ {fields} }}", 9
    ctor = _CTOR_NAMES.get(type(t))
    if ctor is not None:
        args = [getattr(t, a) for a in _CTORS[ctor][1]]
        if ctor == "VecView" and args[-1] is None:
            args = args[:-1]
        if ctor == "None":
            args = []
        if ctor == "Disjoint":
            args = [t.r1[0], t.r1[1], t.r2[0], t.r2[1]]
        return f"{ctor}({', '.join(print_term(a) for a in args)})", 9
    raise SyntaxError_(f"cannot print {t!r}")


# ctor name -> (class, attribute names in argument order)
_CTORS = {
    "Slice": (dsl.Slice, ("p", "n")), "SliceMut": (dsl.SliceMut, ("p", "n")),
    "Prefix": (dsl.Prefix, ("p", "n")), "VecView": (dsl.VecView, ("p", "len", "cap")),
    "Offset": (dsl.Offset, ("p", "k")), "Range": (dsl.Range, ("lo", "hi")),
    "OptionIf": (dsl.OptionIf, ("p", "e")), "ResultIf": (dsl.ResultIf, ("p", "ok", "err")),
    "Closure": (dsl.Closure, ("f", "ctx")), "Pre": (dsl.Pre, ("e",)), "Post": (dsl.Post, ("e",)),
    "Some": (dsl.SomeT, ("e",)), "Ok": (dsl.OkT, ("e",)), "Err": (dsl.ErrT, ("e",)),
    "If": (dsl.If, ("p", "a", "b")), "NonNull": (dsl.NonNull, ("e",)),
    "ValidRegion": (dsl.ValidRegion, ("p", "n")), "ValidCapacity": (dsl.ValidCapacity, ("p", "cap")),
    "Frame": (dsl.Frame, ("e",)), "Disjoint": (dsl.Disjoint, ()),
}
_CTOR_NAMES = {cls: name for name, (cls, _) in _CTORS.items()}


# ------------------------------------------------------------------- lexer

_TOK = re.compile(r"""\s*(?:
    (?P<num>\d+)
  | (?P<id>[A-Za-z_][A-Za-z_0-9]*)
  | (?P<op>=>|->|==|!=|<=|>=|&&|\|\||[-+*!<>(){}\[\],:.&;])
)""", re.X)


def _tokens(s: str) -> list:
    out, pos = [], 0
    s = s.strip()
    while pos < len(s):
        m = _TOK.match(s, pos)
        if not m or m.end() == pos:
            raise SyntaxError_(f"unexpected character at {s[pos:pos + 20]!r}")
        pos = m.end()
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
    out.append(("eof", ""))
    return out


class _Parser:
    def __init__(self, text: str, structs: dict | None = None):
        self.toks = _tokens(text)
        self.i = 0
        self.structs = structs or {}
        self.text = text

    def peek(self, k=0):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def at(self, v, k=0):
        return self.peek(k)[1] == v and self.peek(k)[0] in ("op", "id")

    def take(self):
        t = self.toks[self.i]
        self.i += 1
        return t

    def accept(self, v):
        if self.at(v):
            self.i += 1
            return True
        return False

    def expect(self, v):
        if not self.accept(v):
            raise SyntaxError_(f"expected {v!r} but found {self.peek()[1]!r} in {self.text!r}")

    def done(self):
        if self.peek()[0] != "eof":
            raise SyntaxError_(f"unexpected {self.peek()[1]!r} in {self.text!r}")

    # ------------------------------------------------------------ terms
    def term(self):
        return self.implies()

    def implies(self):
        a = self.or_()
        if self.accept("=>"):
            return dsl.Implies(a, self.implies())
        return a

    def or_(self):
        ps = [self.and_()]
        while self.accept("||"):
            ps.append(self.and_())
        return ps[0] if len(ps) == 1 else dsl.Or(tuple(ps))

    def and_(self):
        ps = [self.cmp()]
        while self.accept("&&"):
            ps.append(self.cmp())
        return ps[0] if len(ps) == 1 else dsl.And(tuple(ps))

    def cmp(self):
        a = self.additive()
        for op in ("==", "!=", "<=", ">=", "<", ">"):
            if self.at(op):
                self.take()
                return dsl.Cmp(op, a, self.additive())
        return a

    def additive(self):
        a = self.cast()
        while self.at("+") or self.at("-"):
            op = self.take()[1]
            a = dsl.Arith(op, a, self.cast())
        return a

    def cast(self):
        a = self.unary()
        while self.accept("as"):
            a = dsl.Cast(a, self.type_())
        return a

    def unary(self):
        if self.accept("*"):
            return dsl.Deref(self.unary())
        if self.at("-") and self.peek(1)[0] == "num":
            self.take()
            return dsl.Const(-int(self.take()[1]), TAny())
        if self.at("!") and self.at("(", 1):
            self.take()
            self.expect("(")
            p = self.term()
            self.expect(")")
            return self.postfix(dsl.Not(p))
        return self.postfix(self.primary())

    def postfix(self, e):
        while self.at("."):
            self.take()
            kind, v = self.take()
            e = dsl.Field(e, int(v) if kind == "num" else v)
        return e

    def primary(self):
        kind, v = self.peek()
        if kind == "num":
            self.take()
            return dsl.Const(int(v), TAny())
        if self.accept("("):
            if self.accept(")"):
                return dsl.Unit()
            first = self.term()
            if self.accept(")"):
                return first
            items = [first]
            while self.accept(","):
                if self.at(")"):
                    break
                items.append(self.term())
            self.expect(")")
            return dsl.Tuple(tuple(items))
        if kind != "id":
            raise SyntaxError_(f"unexpected {v!r} in {self.text!r}")
        self.take()
        if v == "Return":
            return dsl.Return()
        if v == "None" and not self.at("("):
            return dsl.NoneT()
        if v == "true":
            return dsl.TrueP()
        if v in _CTORS and self.at("("):
            self.take()
            args = []
            while not self.accept(")"):
                args.append(self.term())
                self.accept(",")
            cls, names = _CTORS[v]
            if v == "Disjoint":
                return dsl.Disjoint((args[0], args[1]), (args[2], args[3]))
            if v == "VecView" and len(args) == 2:
                args.append(None)
            if len(args) != len(names):
                raise SyntaxError_(f"{v} takes {len(names)} arguments, got {len(args)}")
            return cls(**dict(zip(names, args)))
        if v[:1].isupper() and self.at("{"):
            self.take()
            fields = []
            while not self.accept("}"):
                fname = self.take()[1]
                self.expect(":")
                fields.append((fname, self.term()))
                self.accept(",")
            return dsl.StructLit(v, tuple(fields))
        return dsl.Var(v)

    # ------------------------------------------------------------ types
    def type_(self) -> Type:
        if self.accept("&"):
            mut = self.accept("mut")
            if self.accept("["):
                elem = self.type_()
                self.expect("]")
                return RSlice(elem, mut)
            return RRef(self.type_(), mut)
        if self.accept("("):
            items = []
            while not self.accept(")"):
                items.append(self.type_())
                self.accept(",")
            return RTuple(tuple(items)) if items else RUnit()
        if self.accept("impl") or self.accept("dyn"):
            self.take()  # Fn / FnMut / FnOnce
            self.expect("(")
            params = []
            while not self.accept(")"):
                params.append(self.type_())
                self.accept(",")
            ret = self.type_() if self.accept("->") else RUnit()
            return RClosure(tuple(params), ret)
        name = self.take()[1]
        scalars = {"i8": RInt(8, True), "i16": RInt(16, True), "i32": RInt(32, True), "i64": RInt(64, True),
                   "isize": RInt(64, True), "u8": RInt(8, False), "u16": RInt(16, False), "u32": RInt(32, False),
                   "u64": RInt(64, False), "usize": RInt(64, False), "bool": RBool()}
        if name in scalars:
            return scalars[name]
        args = []
        if self.accept("<"):
            while not self.accept(">"):
                args.append(self.type_())
                self.accept(",")
        if name == "Vec":
            return RVec(args[0])
        if name == "Option":
            return ROption(args[0])
        if name == "Result":
            return RResult(args[0], args[1])
        if name == "Range":
            return RRange(args[0])
        if name in self.structs:
            return self.structs[name]
        raise SyntaxError_(f"unknown type {name!r}")

    def signature(self) -> dsl.RSig:
        self.expect("fn")
        name = self.take()[1]
        self.expect("(")
        params = []
        while not self.accept(")"):
            self.accept("mut")
            pname = self.take()[1]
            self.expect(":")
            params.append((pname, self.type_()))
            self.accept(",")
        ret = self.type_() if self.accept("->") else RUnit()
        return dsl.RSig(name, params, ret)


def parse_term(text: str, structs: dict | None = None):
    p = _Parser(text, structs)
    t = p.term()
    p.done()
    return t


def parse_type(text: str, structs: dict | None = None) -> Type:
    p = _Parser(text, structs)
    t = p.type_()
    p.done()
    return t


def parse_signature(text: str, structs: dict | None = None) -> dsl.RSig:
    p = _Parser(text.strip().rstrip(";").rstrip("{").strip(), structs)
    s = p.signature()
    p.done()
    return s


def print_signature(sig: dsl.RSig) -> str:
    ret = "" if isinstance(sig.ret, RUnit) else f" -> {print_type(sig.ret)}"
    return f"fn {sig.name}({', '.join(f'{n}: {print_type(t)}' for n, t in sig.params)}){ret}"


def parse_struct_decls(text: str) -> dict:
    """`struct Person { age: i32, name: i32 }` declarations -> {name: RStruct}. Fields may
    refer to structs declared earlier; `#[...]` attributes and `pub` are ignored."""
    from .types import RStruct
    structs: dict = {}
    body = re.sub(r"#\[[^\]]*\]", "", text)
    body = re.sub(r"//[^\n]*", "", body).replace("pub ", "")
    for m in re.finditer(r"struct\s+([A-Za-z_]\w*)\s*\{([^}]*)\}", body):
        fields = []
        for part in m.group(2).split(","):
            if part.strip():
                fname, ftype = part.split(":", 1)
                fields.append((fname.strip(), parse_type(ftype.strip(), structs)))
        structs[m.group(1)] = RStruct(m.group(1), tuple(fields))
    return structs


def print_struct_decls(structs: dict) -> str:
    out = []
    for s in structs.values():
        fields = ", ".join(f"{f}: {print_type(t)}" for f, t in s.fields)
        out.append(f"#[derive(Debug, Clone, Copy, PartialEq, Eq)]\nstruct {s.name} {{ {fields} }}")
    return "\n".join(out)

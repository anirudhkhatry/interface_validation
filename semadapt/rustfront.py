"""Rust front end: a parser and symbolic interpreter for a safe-Rust subset.

This is the "simplified extracted semantic IR" route of plan section 7: instead of
lowering to MIR we interpret the source of the migrated function directly, with
Rust's debug semantics (arithmetic overflow, out-of-bounds indexing, `unwrap` on
`None` and explicit `panic!` all end the path with a 'panic' outcome).

Supported: integer/bool scalars, `&[T]`, `&mut [T]`, `&mut Vec<T>`, `Vec<T>` locals,
`Option`/`Result`, tuples, ranges, closures (`impl Fn*`, generic `F: FnMut(..)`),
structs with named fields (literals, field reads, field assignment through `&mut`),
`let`/assignment/compound assignment, `if`/`if let`/`match`/`for`/`while`/`loop`,
`?`, and the common slice/iterator/integer methods used by the benchmarks.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import z3

from . import dsl
from .engine import BoundExceeded, Outcome, PathCtx
from .ranges import no_overflow
from .types import (RBool, RClosure, RInt, ROption, RRange, RRef, RResult, RSlice, RStruct,
                    RTuple, RUnit, RVec, Type, R_USIZE)
from .values import (BV64, BoolV, ClosureV, IntV, OptV, RangeV, ResV, SeqV, StructV, TupleV, UnitV,
                     as_bool, convert_int, get_path, set_path, u64)


class RustUnsupported(Exception):
    pass


class PanicSignal(Exception):
    pass


# ------------------------------------------------------------------ lexer

_INT_SUFFIX = r"usize|isize|u8|u16|u32|u64|i8|i16|i32|i64"
_TOKEN = re.compile(rf"""
  (?P<ws>\s+|//[^\n]*|/\*.*?\*/)
| (?P<str>"(?:\\.|[^"\\])*")
| (?P<byte>b'(?:\\.|[^'\\])')
| (?P<life>'[A-Za-z_]\w*(?!'))
| (?P<num>0x[0-9a-fA-F_]+|\d[\d_]*)(?P<suf>{_INT_SUFFIX})?
| (?P<ident>[A-Za-z_]\w*)
| (?P<punct>\.\.=|::|->|=>|==|!=|<=|>=|&&|\|\||\+=|-=|\*=|/=|%=|\.\.|[-+*/%<>=!&|^.,;:(){{}}\[\]?\#])
""", re.S | re.X)


@dataclass
class Tok:
    kind: str
    text: str
    suffix: str | None = None


def tokenize(src: str) -> list[Tok]:
    toks, pos = [], 0
    while pos < len(src):
        m = _TOKEN.match(src, pos)
        if not m:
            raise RustUnsupported(f"cannot tokenize at: {src[pos:pos + 30]!r}")
        pos = m.end()
        kind = m.lastgroup if m.lastgroup != "suf" else "num"
        if m.group("ws") is not None or m.group("life") is not None:
            continue
        if m.group("num") is not None:
            toks.append(Tok("num", m.group("num").replace("_", ""), m.group("suf")))
        elif m.group("str") is not None:
            toks.append(Tok("str", m.group("str")))
        elif m.group("byte") is not None:
            body = m.group("byte")[2:-1]
            esc = {"\\n": 10, "\\t": 9, "\\0": 0, "\\\\": 92, "\\'": 39}
            toks.append(Tok("num", str(esc[body] if body in esc else ord(body)), "u8"))
        elif m.group("ident") is not None:
            toks.append(Tok("ident", m.group("ident")))
        else:
            toks.append(Tok("punct", m.group("punct")))
        del kind
    toks.append(Tok("eof", ""))
    return toks


# -------------------------------------------------------------------- AST


class N:
    """Generic AST node: N('kind', field=...)."""

    def __init__(self, kind, **kw):
        self.kind = kind
        self.__dict__.update(kw)

    def __repr__(self):
        fields = ", ".join(f"{k}={v!r}" for k, v in self.__dict__.items() if k != "kind")
        return f"N({self.kind}, {fields})"


@dataclass
class RFunction:
    name: str
    params: list   # [(name, Type, mutable_binding)]
    ret: Type
    body: N

    @property
    def sig(self) -> dsl.RSig:
        return dsl.RSig(self.name, [(n, t) for n, t, _ in self.params], self.ret)


@dataclass
class RProgram:
    functions: dict
    source: str
    structs: dict = field(default_factory=dict)  # name -> RStruct

    def __getitem__(self, name) -> RFunction:
        return self.functions[name]


_SCALARS = {"i8": RInt(8, True), "i16": RInt(16, True), "i32": RInt(32, True), "i64": RInt(64, True),
            "isize": RInt(64, True), "u8": RInt(8, False), "u16": RInt(16, False),
            "u32": RInt(32, False), "u64": RInt(64, False), "usize": RInt(64, False), "bool": RBool()}

_BLOCKLIKE = ("if", "match", "for", "while", "loop", "unsafe")


class Parser:
    def __init__(self, src: str):
        self.toks = tokenize(src)
        self.i = 0
        self.generics: dict = {}
        self.structs: dict = {}   # name -> RStruct
        self.no_struct = 0        # >0 while parsing `if`/`while`/`match`/`for` heads

    # -------------------------------------------------------- helpers
    def peek(self, k=0) -> Tok:
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self) -> Tok:
        t = self.toks[self.i]
        self.i += 1
        return t

    def at(self, text, k=0) -> bool:
        t = self.peek(k)
        return t.text == text and t.kind in ("punct", "ident")

    def accept(self, text) -> bool:
        if self.at(text):
            self.i += 1
            return True
        return False

    def expect(self, text):
        if not self.accept(text):
            t = self.peek()
            raise RustUnsupported(f"expected {text!r}, found {t.text!r}")

    def ident(self) -> str:
        t = self.next()
        if t.kind != "ident":
            raise RustUnsupported(f"expected identifier, found {t.text!r}")
        return t.text

    def skip_balanced(self, open_, close):
        depth = 0
        while True:
            t = self.next()
            if t.text == open_:
                depth += 1
            elif t.text == close:
                depth -= 1
                if depth == 0:
                    return

    # ---------------------------------------------------------- items
    def collect_structs(self):
        """Pre-pass: struct declarations anywhere in the file (fields may use later ones)."""
        starts = [k for k, t in enumerate(self.toks[:-2])
                  if t.text == "struct" and t.kind == "ident" and self.toks[k + 2].text == "{"]
        pending = list(starts)
        while pending:
            progress, left = False, []
            for k in pending:
                self.i = k
                try:
                    st = self.struct_decl()
                except RustUnsupported:
                    left.append(k)
                    continue
                self.structs[st.name] = st
                progress = True
            if not progress:
                self.i = left[0]
                self.struct_decl()  # re-raise the real error
            pending = left
        self.i = 0

    def struct_decl(self) -> RStruct:
        self.expect("struct")
        name = self.ident()
        self.expect("{")
        fields = []
        while not self.accept("}"):
            self.accept("pub")
            fname = self.ident()
            self.expect(":")
            fields.append((fname, self.type_()))
            self.accept(",")
        return RStruct(name, tuple(fields))

    def program(self) -> dict:
        self.collect_structs()
        fns = {}
        while self.peek().kind != "eof":
            if self.at("#"):
                self.next()
                self.accept("!")
                self.skip_balanced("[", "]")
            elif self.accept("use"):
                while not self.accept(";"):
                    self.next()
            elif self.accept("pub"):
                if self.at("("):
                    self.skip_balanced("(", ")")
            elif self.at("fn"):
                f = self.function()
                fns[f.name] = f
            elif self.at("mod") or self.at("impl") or self.at("struct"):
                while not self.at("{") and not self.at(";"):
                    self.next()
                if self.accept(";"):
                    continue
                self.skip_balanced("{", "}")
            else:
                raise RustUnsupported(f"unexpected item token {self.peek().text!r}")
        return fns

    def function(self) -> RFunction:
        self.expect("fn")
        name = self.ident()
        self.generics = {}
        if self.accept("<"):
            while not self.accept(">"):
                g = self.ident()
                if self.accept(":"):
                    self.generics[g] = self.type_bound()
                self.accept(",")
        self.expect("(")
        params = []
        while not self.accept(")"):
            mut = self.accept("mut")
            pname = self.ident()
            self.expect(":")
            params.append((pname, self.type_(), mut))
            self.accept(",")
        ret = self.type_() if self.accept("->") else RUnit()
        if self.accept("where"):
            while not self.at("{"):
                g = self.ident()
                self.expect(":")
                self.generics[g] = self.type_bound()
                self.accept(",")
        body = self.block()
        return RFunction(name, params, ret, body)

    def type_bound(self) -> Type:
        t = self.type_()
        while self.accept("+"):
            self.type_()
        return t

    def type_(self) -> Type:
        if self.accept("&"):
            mut = self.accept("mut")
            if self.accept("["):
                elem = self.type_()
                self.expect("]")
                return RSlice(elem, mut)
            if self.accept("dyn"):
                return self.fn_trait()
            return RRef(self.type_(), mut)
        if self.accept("("):
            items = []
            while not self.accept(")"):
                items.append(self.type_())
                self.accept(",")
            return RTuple(tuple(items)) if items else RUnit()
        if self.accept("impl") or self.accept("dyn"):
            return self.fn_trait()
        if self.at("Fn") or self.at("FnMut") or self.at("FnOnce"):
            return self.fn_trait()
        path = [self.ident()]
        while self.accept("::"):
            path.append(self.ident())
        head = path[-1]
        args = []
        if self.accept("<"):
            while not self.accept(">"):
                args.append(self.type_())
                self.accept(",")
        if head in _SCALARS:
            return _SCALARS[head]
        if head == "Vec":
            return RVec(args[0])
        if head == "Option":
            return ROption(args[0])
        if head == "Result":
            return RResult(args[0], args[1])
        if head == "Range":
            return RRange(args[0])
        if head in self.generics:
            return self.generics[head]
        if head in self.structs:
            return self.structs[head]
        raise RustUnsupported(f"type {'::'.join(path)}")

    def fn_trait(self) -> Type:
        kind = self.ident()
        if kind not in ("Fn", "FnMut", "FnOnce"):
            raise RustUnsupported(f"trait {kind}")
        self.expect("(")
        params = []
        while not self.accept(")"):
            params.append(self.type_())
            self.accept(",")
        ret = self.type_() if self.accept("->") else RUnit()
        return RClosure(tuple(params), ret)

    # ------------------------------------------------------- statements
    def block(self) -> N:
        self.expect("{")
        stmts, tail = [], None
        while not self.accept("}"):
            if self.accept(";"):
                continue
            if self.at("let"):
                stmts.append(self.let())
                continue
            blocklike = self.peek().text in _BLOCKLIKE or self.at("{")
            e = self.expr_blocklike() if blocklike else self.expr()
            if self.accept(";"):
                stmts.append(N("expr", e=e))
            elif self.at("}"):
                tail = e
            elif blocklike:
                stmts.append(N("expr", e=e))
            else:
                raise RustUnsupported(f"expected ';' after expression, found {self.peek().text!r}")
        return N("block", stmts=stmts, tail=tail)

    def expr_blocklike(self) -> N:
        e = self.primary()
        # allow method chains on block-like expressions, e.g. `match .. {}.unwrap()`
        while self.at(".") or self.at("?"):
            e = self.postfix_one(e)
        return e

    def let(self) -> N:
        self.expect("let")
        pat = self.pattern()
        ty = self.type_() if self.accept(":") else None
        init = self.expr() if self.accept("=") else None
        self.expect(";")
        return N("let", pat=pat, ty=ty, init=init)

    # ----------------------------------------------------- expressions
    def expr(self) -> N:
        lhs = self.range_expr()
        for op in ("=", "+=", "-=", "*=", "/=", "%="):
            if self.at(op):
                self.next()
                return N("assign", op=op, target=lhs, value=self.expr())
        return lhs

    def starts_expr(self) -> bool:
        t = self.peek()
        if t.kind in ("num", "ident", "str"):
            return t.text not in ("else",)
        return t.text in ("(", "[", "-", "!", "*", "&", "|", "||")

    def range_expr(self) -> N:
        if self.at("..") or self.at("..="):
            incl = self.next().text == "..="
            hi = self.binary(0) if self.starts_expr() else None
            return N("range", lo=None, hi=hi, incl=incl)
        lo = self.binary(0)
        if self.at("..") or self.at("..="):
            incl = self.next().text == "..="
            hi = self.binary(0) if self.starts_expr() and not self.at("{") else None
            return N("range", lo=lo, hi=hi, incl=incl)
        return lo

    _BP = {"||": 1, "&&": 2, "==": 3, "!=": 3, "<": 3, ">": 3, "<=": 3, ">=": 3,
           "|": 4, "^": 5, "&": 6, "+": 8, "-": 8, "*": 9, "/": 9, "%": 9}

    def binary(self, min_bp: int) -> N:
        lhs = self.unary()
        while True:
            t = self.peek()
            if t.kind == "ident" and t.text == "as" and min_bp <= 10:
                self.next()
                lhs = N("cast", e=lhs, ty=self.type_())
                continue
            if t.kind != "punct" or t.text not in self._BP:
                return lhs
            # `<<` / `>>` arrive as two tokens
            op = t.text
            if op in ("<", ">") and self.peek(1).text == op:
                bp, width = 7, 2
                op = op * 2
            else:
                bp, width = self._BP[op], 1
            if bp < min_bp:
                return lhs
            for _ in range(width):
                self.next()
            rhs = self.binary(bp + 1)
            lhs = N("bin", op=op, l=lhs, r=rhs)

    def unary(self) -> N:
        if self.accept("-"):
            return N("neg", e=self.unary())
        if self.accept("!"):
            return N("not", e=self.unary())
        if self.accept("*"):
            return N("deref", e=self.unary())
        if self.accept("&"):
            mut = self.accept("mut")
            return N("ref", e=self.unary(), mut=mut)
        if self.at("&&"):  # `&&x`
            self.next()
            return N("ref", e=N("ref", e=self.unary(), mut=False), mut=False)
        return self.postfix(self.primary())

    def postfix(self, e: N) -> N:
        while self.at(".") or self.at("[") or self.at("(") or self.at("?"):
            e = self.postfix_one(e)
        return e

    def postfix_one(self, e: N) -> N:
        if self.accept("?"):
            return N("try", e=e)
        if self.accept("["):
            idx = self.expr()
            self.expect("]")
            return N("index", e=e, idx=idx)
        if self.accept("("):
            return N("call", f=e, args=self.args(")"))
        self.expect(".")
        t = self.next()
        if t.kind == "num":
            return N("field", e=e, index=int(t.text))
        name = t.text
        turbofish = None
        if self.accept("::"):
            self.expect("<")
            turbofish = self.type_()
            self.expect(">")
        if self.accept("("):
            return N("method", recv=e, name=name, args=self.args(")"), turbofish=turbofish)
        if turbofish is None:
            return N("field", e=e, index=name)
        raise RustUnsupported(f"field access .{name}")

    def args(self, close) -> list:
        out = []
        while not self.accept(close):
            out.append(self.expr())
            self.accept(",")
        return out

    def primary(self) -> N:
        t = self.peek()
        if t.kind == "num":
            self.next()
            v = int(t.text, 16) if t.text.startswith("0x") else int(t.text)
            return N("lit", value=v, suffix=t.suffix)
        if t.kind == "str":
            self.next()
            return N("str", value=t.text)
        if self.at("("):
            self.next()
            if self.accept(")"):
                return N("unit")
            first = self.expr()
            if self.accept(")"):
                return first
            items = [first]
            while self.accept(","):
                if self.at(")"):
                    break
                items.append(self.expr())
            self.expect(")")
            return N("tuple", items=items)
        if self.at("["):
            self.next()
            items = self.args("]")
            return N("array", items=items)
        if self.at("{"):
            return self.block()
        if self.at("|") or self.at("||") or self.at("move"):
            return self.closure()
        if t.kind == "ident":
            kw = t.text
            if kw == "if":
                return self.if_()
            if kw == "match":
                return self.match()
            if kw == "for":
                self.next()
                pat = self.pattern()
                self.expect("in")
                it = self.head_expr()
                return N("for", pat=pat, iter=it, body=self.block())
            if kw == "while":
                self.next()
                if self.accept("let"):
                    pat = self.pattern()
                    self.expect("=")
                    return N("whilelet", pat=pat, e=self.head_expr(), body=self.block())
                return N("while", cond=self.head_expr(), body=self.block())
            if kw == "loop":
                self.next()
                return N("loop", body=self.block())
            if kw == "unsafe":
                raise RustUnsupported("unsafe blocks")
            if kw == "return":
                self.next()
                v = self.expr() if self.starts_expr() else None
                return N("return", e=v)
            if kw == "break":
                self.next()
                return N("break")
            if kw == "continue":
                self.next()
                return N("continue")
            if kw in ("true", "false"):
                self.next()
                return N("bool", value=kw == "true")
            self.next()
            path = [kw]
            while self.at("::") and self.peek(1).kind == "ident":
                self.next()
                path.append(self.ident())
            if self.at("!"):  # macro
                self.next()
                close = {"(": ")", "[": "]", "{": "}"}[self.next().text]
                if path[-1] == "vec" and close == "]":
                    first_items = []
                    if not self.accept("]"):
                        first = self.expr()
                        if self.accept(";"):
                            n = self.expr()
                            self.expect("]")
                            return N("vecrep", e=first, n=n)
                        first_items = [first]
                        while self.accept(","):
                            if self.at("]"):
                                break
                            first_items.append(self.expr())
                        self.expect("]")
                    return N("vec", items=first_items)
                return N("macro", name=path[-1], args=self.args(close))
            if len(path) == 1 and path[0] in self.structs and self.at("{") and not self.no_struct:
                return self.struct_lit(path[0])
            return N("path", path=path)
        raise RustUnsupported(f"unexpected token {t.text!r}")

    def struct_lit(self, name) -> N:
        self.expect("{")
        fields = []
        while not self.accept("}"):
            fname = self.ident()
            value = self.expr() if self.accept(":") else N("path", path=[fname])  # shorthand
            fields.append((fname, value))
            self.accept(",")
        return N("structlit", name=name, fields=fields)

    def head_expr(self) -> N:
        """An expression in `if`/`while`/`match`/`for` head position (no struct literals)."""
        self.no_struct += 1
        try:
            return self.expr()
        finally:
            self.no_struct -= 1

    def if_(self) -> N:
        self.expect("if")
        if self.accept("let"):
            pat = self.pattern()
            self.expect("=")
            scrut = self.head_expr()
            then = self.block()
            els = self.else_()
            return N("iflet", pat=pat, e=scrut, then=then, els=els)
        cond = self.head_expr()
        then = self.block()
        return N("if", cond=cond, then=then, els=self.else_())

    def else_(self):
        if not self.accept("else"):
            return None
        if self.at("if"):
            return self.if_()
        return self.block()

    def match(self) -> N:
        self.expect("match")
        scrut = self.head_expr()
        self.expect("{")
        arms = []
        while not self.accept("}"):
            pats = [self.pattern()]
            while self.accept("|"):
                pats.append(self.pattern())
            guard = self.expr() if self.accept("if") else None
            self.expect("=>")
            blocklike = self.peek().text in _BLOCKLIKE or self.at("{")
            body = self.expr_blocklike() if blocklike else self.expr()
            self.accept(",")
            arms.append((pats, guard, body))
        return N("match", e=scrut, arms=arms)

    def closure(self) -> N:
        self.accept("move")
        params = []
        if not self.accept("||"):
            self.expect("|")
            while not self.accept("|"):
                pat = self.pattern()
                if self.accept(":"):
                    self.type_()
                params.append(pat)
                self.accept(",")
        if self.accept("->"):
            self.type_()
            body = self.block()
        else:
            body = self.expr()
        return N("closure", params=params, body=body)

    def pattern(self) -> N:
        if self.accept("&"):
            self.accept("mut")
            return N("pref", p=self.pattern())
        if self.accept("mut"):
            return N("pbind", name=self.ident(), mut=True)
        if self.accept("("):
            items = []
            while not self.accept(")"):
                items.append(self.pattern())
                self.accept(",")
            return N("ptuple", items=items)
        if self.accept("-"):
            t = self.next()
            return N("plit", value=-int(t.text))
        t = self.next()
        if t.kind == "num":
            if self.at("..=") or self.at(".."):
                incl = self.next().text == "..="
                hi = int(self.next().text)
                return N("prange", lo=int(t.text), hi=hi if incl else hi - 1)
            return N("plit", value=int(t.text))
        if t.text == "_":
            return N("pwild")
        if t.text in ("true", "false"):
            return N("pbool", value=t.text == "true")
        name = t.text
        while self.accept("::"):
            name = self.ident()
        if self.accept("("):
            subs = []
            while not self.accept(")"):
                subs.append(self.pattern())
                self.accept(",")
            return N("pctor", name=name, subs=subs)
        if name == "None":
            return N("pctor", name="None", subs=[])
        return N("pbind", name=name, mut=False)


def parse_rust(src: str) -> RProgram:
    p = Parser(src)
    return RProgram(p.program(), src, p.structs)


def parse_rust_items(src: str) -> tuple[dict, dict]:
    """(functions, structs) of a Rust file; files with only struct declarations are fine."""
    prog = parse_rust(src)
    return prog.functions, prog.structs


# ------------------------------------------------------------ interpreter


@dataclass
class LitV:
    """An integer literal whose type is not yet fixed by inference."""
    value: int


class Cell:
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value


@dataclass
class RefV:
    """A reference: to the whole value in `cell`, or to element `idx` of the sequence in it,
    optionally narrowed to a struct field `path`."""
    cell: Cell
    idx: object = None
    mut: bool = True
    path: tuple = ()


@dataclass
class IterV:
    src: tuple          # ('seq', SeqV) | ('ref', RefV) | ('range', lo, hi)
    ops: list
    rev: bool = False


class _Return(Exception):
    def __init__(self, v):
        self.v = v


class _NoMerge(Exception):
    """Two branch states cannot be merged; the caller falls back to forking."""


_LOOPS = ("for", "while", "whilelet", "loop")


def _escapes(node, in_loop: bool = False) -> bool:
    """Non-local control flow (return, `?`, or break/continue leaving `node`)."""
    if isinstance(node, N):
        if node.kind in ("return", "try"):
            return True
        if node.kind in ("break", "continue"):
            return not in_loop
        if node.kind == "closure":
            return False
        nested = in_loop or node.kind in _LOOPS
        return any(_escapes(v, nested) for k, v in node.__dict__.items() if k != "kind")
    if isinstance(node, (list, tuple)):
        return any(_escapes(x, in_loop) for x in node)
    return False


def _refs_in(v):
    if isinstance(v, RefV):
        yield v
    elif isinstance(v, TupleV):
        for x in v.items:
            yield from _refs_in(x)


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


def lit_to(v: LitV, t: Type) -> IntV:
    if isinstance(t, RRef):
        t = t.inner
    if not isinstance(t, RInt):
        raise RustUnsupported(f"integer literal used at type {t}")
    return IntV(z3.BitVecVal(v.value, t.bits), t.bits, t.signed)


def type_of(v) -> Type | None:
    if isinstance(v, IntV):
        return RInt(v.bits, v.signed)
    if isinstance(v, BoolV):
        return RBool()
    return None


class RInterp:
    def __init__(self, prog: RProgram, ctx: PathCtx, N: int):
        self.prog = prog
        self.ctx = ctx
        self.N = N
        self.scopes: list[dict] = []
        self.depth = 0

    # ------------------------------------------------------------ entry
    def run(self, fname: str, args: list) -> Outcome:
        fn = self.prog[fname]
        post_cells = {}
        bound = []
        for (pname, ptype, _), a in zip(fn.params, args):
            if isinstance(ptype, (RSlice, RRef)) and ptype.mut:
                cell = Cell(a)
                post_cells[pname] = cell
                bound.append(RefV(cell))
            else:
                bound.append(a)
        try:
            v = self.call_fn(fn, bound)
        except PanicSignal as e:
            return Outcome("panic", msg=str(e), post={k: c.value for k, c in post_cells.items()})
        return Outcome("ret", v, post={k: c.value for k, c in post_cells.items()})

    def call_fn(self, fn: RFunction, args: list):
        self.depth += 1
        if self.depth > 16:
            raise RustUnsupported("recursion too deep")
        saved = self.scopes
        self.scopes = [{}]
        for (pname, ptype, _), a in zip(fn.params, args):
            self.scopes[0][pname] = Cell(self.coerce(a, ptype))
        try:
            v = self.eval(fn.body)
        except _Return as r:
            v = r.v
        finally:
            self.scopes = saved
            self.depth -= 1
        return self.coerce(v, fn.ret)

    # ------------------------------------------------------------ helpers
    def panic(self, msg):
        self.ctx.commit_guards()
        raise PanicSignal(msg)

    def lookup(self, name) -> Cell:
        for s in reversed(self.scopes):
            if name in s:
                return s[name]
        raise RustUnsupported(f"unknown variable {name}")

    def val(self, v):
        """Auto-deref."""
        while isinstance(v, RefV):
            base = v.cell.value if v.idx is None else v.cell.value.elem(v.idx)
            for f in v.path:
                base = self.val(base).fields[f]
            v = base
        return v

    def write_ref(self, r: RefV, v):
        if r.path:
            whole = RefV(r.cell, r.idx, r.mut)
            cur = self.val(whole)
            new = set_path(cur, r.path, self.coerce_like(v, get_path(cur, r.path)))
            self.write_ref(whole, new)
            return
        if r.idx is None:
            old = self.val(r.cell.value) if not isinstance(r.cell.value, RefV) else None
            if isinstance(r.cell.value, RefV):
                self.write_ref(r.cell.value, v)
                return
            r.cell.value = self.coerce_like(v, old)
        else:
            seq = r.cell.value
            if isinstance(seq, RefV):
                self.write_ref(RefV(seq.cell, r.idx), v) if seq.idx is None else self.panic("nested element ref")
                return
            ev = self.to_int(v, RInt(seq.elem_bits, seq.elem_signed))
            r.cell.value = SeqV(z3.Store(seq.arr, seq.off + r.idx, ev.term), seq.off, seq.len,
                                seq.elem_bits, seq.elem_signed, seq.kind, seq.cap)

    def coerce_like(self, v, old):
        v = self.val(v)
        if isinstance(v, LitV) and isinstance(old, IntV):
            return IntV(z3.BitVecVal(v.value, old.bits), old.bits, old.signed)
        return v

    def to_int(self, v, t: RInt) -> IntV:
        v = self.val(v)
        if isinstance(v, LitV):
            return lit_to(v, t)
        if isinstance(v, IntV):
            return v
        raise RustUnsupported(f"expected integer, got {v}")

    def coerce(self, v, t: Type):
        """Fix literal types and empty-vector element types against a declared type."""
        if t is None:
            return v
        if isinstance(v, RefV):
            return v
        if isinstance(v, LitV):
            return lit_to(v, t)
        if isinstance(t, RRef):
            return self.coerce(v, t.inner)
        if isinstance(t, ROption) and isinstance(v, OptV):
            return OptV(v.some, None if v.val is None else self.coerce(v.val, t.inner))
        if isinstance(t, RResult) and isinstance(v, ResV):
            return ResV(v.ok, None if v.okv is None else self.coerce(v.okv, t.ok),
                        None if v.errv is None else self.coerce(v.errv, t.err))
        if isinstance(t, RTuple) and isinstance(v, TupleV):
            return TupleV([self.coerce(x, ty) for x, ty in zip(v.items, t.items)])
        if isinstance(t, RStruct) and isinstance(v, StructV):
            return StructV(v.name, {n: self.coerce(x, t.field(n)) for n, x in v.fields.items()})
        if isinstance(t, (RVec, RSlice)) and isinstance(v, SeqV) and v.elem_bits is None:
            e = t.elem
            return SeqV(z3.K(BV64, z3.BitVecVal(0, e.bits)), v.off, v.len, e.bits, e.signed, v.kind, v.cap)
        return v

    def int_pair(self, a, b):
        a, b = self.val(a), self.val(b)
        if isinstance(a, LitV) and isinstance(b, IntV):
            a = lit_to(a, RInt(b.bits, b.signed))
        elif isinstance(b, LitV) and isinstance(a, IntV):
            b = lit_to(b, RInt(a.bits, a.signed))
        if isinstance(a, IntV) and isinstance(b, IntV) and (a.bits, a.signed) != (b.bits, b.signed):
            raise RustUnsupported(f"mismatched integer types {type_of(a)} / {type_of(b)}")
        return a, b

    # -------------------------------------------------------- statements
    def eval_block(self, b: N):
        self.scopes.append({})
        try:
            for s in b.stmts:
                if s.kind == "let":
                    v = self.eval(s.init) if s.init is not None else None
                    if s.ty is not None:
                        v = self.coerce(v, s.ty)
                    cond, binds = self.match_pat(s.pat, v)
                    for name, bv in binds:
                        self.scopes[-1][name] = Cell(bv)
                else:
                    self.eval(s.e)
            return self.eval(b.tail) if b.tail is not None else UnitV()
        finally:
            self.scopes.pop()

    # ------------------------------------------------------- expressions
    def eval(self, e: N):
        m = getattr(self, f"e_{e.kind}", None)
        if m is None:
            raise RustUnsupported(f"expression kind {e.kind}")
        return m(e)

    def e_block(self, e):
        return self.eval_block(e)

    def e_lit(self, e):
        if e.suffix:
            t = _SCALARS[e.suffix]
            return IntV(z3.BitVecVal(e.value, t.bits), t.bits, t.signed)
        return LitV(e.value)

    def e_bool(self, e):
        return BoolV(z3.BoolVal(e.value))

    def e_unit(self, e):
        return UnitV()

    def e_str(self, e):
        return e.value

    def e_tuple(self, e):
        return TupleV([self.val(self.eval(x)) for x in e.items])

    def e_array(self, e):
        return self.e_vec(e)

    def e_vec(self, e):
        items = [self.val(self.eval(x)) for x in e.items]
        bits, signed = 32, True
        for it in items:
            if isinstance(it, IntV):
                bits, signed = it.bits, it.signed
        arr = z3.K(BV64, z3.BitVecVal(0, bits))
        for k, it in enumerate(items):
            arr = z3.Store(arr, u64(k), self.to_int(it, RInt(bits, signed)).term)
        n = u64(len(items))
        return SeqV(arr, u64(0), n, bits, signed, "vec", n)

    def e_vecrep(self, e):
        v = self.val(self.eval(e.e))
        n = self.to_int(self.eval(e.n), R_USIZE)
        t = type_of(v) or RInt(32, True)
        x = self.to_int(v, t)
        return SeqV(z3.K(BV64, x.term), u64(0), n.term, x.bits, x.signed, "vec", n.term)

    def e_path(self, e):
        p = e.path
        if len(p) == 1:
            name = p[0]
            if name == "None":
                return OptV(z3.BoolVal(False), None)
            return self.lookup(name).value
        if p[-1] in ("MAX", "MIN") and p[0] in _SCALARS:
            t = _SCALARS[p[0]]
            if p[-1] == "MAX":
                v = (1 << (t.bits - 1)) - 1 if t.signed else (1 << t.bits) - 1
            else:
                v = -(1 << (t.bits - 1)) if t.signed else 0
            return IntV(z3.BitVecVal(v, t.bits), t.bits, t.signed)
        return ("fnpath", p)

    def e_ref(self, e):
        # `&x` / `&mut x`: references to places; immutable refs to values are just values
        if e.mut:
            return self.place(e.e)
        v = self.eval(e.e)
        return v

    def e_deref(self, e):
        return self.val(self.eval(e.e))

    def e_neg(self, e):
        v = self.val(self.eval(e.e))
        if isinstance(v, LitV):
            return LitV(-v.value)
        if not v.signed:
            raise RustUnsupported("negation of unsigned")
        if not self.ctx.branch(v.term != z3.BitVecVal(1 << (v.bits - 1), v.bits)):
            self.panic("attempt to negate with overflow")
        return IntV(-v.term, v.bits, v.signed)

    def e_not(self, e):
        v = self.val(self.eval(e.e))
        if isinstance(v, BoolV):
            return BoolV(z3.Not(v.term))
        if isinstance(v, IntV):
            return IntV(~v.term, v.bits, v.signed)
        if isinstance(v, LitV):
            return LitV(~v.value)
        raise RustUnsupported("! on non-bool")

    def e_cast(self, e):
        v = self.val(self.eval(e.e))
        t = e.ty
        if not isinstance(t, RInt):
            raise RustUnsupported(f"cast to {t}")
        if isinstance(v, LitV):
            return lit_to(LitV(v.value % (1 << t.bits) if not t.signed else v.value), t)
        if isinstance(v, BoolV):
            return IntV(z3.If(v.term, z3.BitVecVal(1, t.bits), z3.BitVecVal(0, t.bits)), t.bits, t.signed)
        return convert_int(v, t.bits, t.signed)

    def e_bin(self, e):
        op = e.op
        if op in ("&&", "||"):
            lhs = as_bool(self.val(self.eval(e.l)))
            if self.both_possible(lhs):
                rhs = lambda: BoolV(as_bool(self.val(self.eval(e.r))))
                const = lambda v: (lambda: BoolV(z3.BoolVal(v)))
                try:
                    if op == "&&":
                        return self.speculate(lhs, rhs, const(False))
                    return self.speculate(lhs, const(True), rhs)
                except _NoMerge:
                    pass
            short = self.ctx.branch(lhs)
            if op == "&&" and not short:
                return BoolV(z3.BoolVal(False))
            if op == "||" and short:
                return BoolV(z3.BoolVal(True))
            return BoolV(as_bool(self.val(self.eval(e.r))))
        return self.binop(op, self.eval(e.l), self.eval(e.r))

    def binop(self, op, a, b):
        a, b = self.val(a), self.val(b)
        if isinstance(a, BoolV) and isinstance(b, BoolV):
            x, y = a.term, b.term
            r = {"==": x == y, "!=": x != y, "&": z3.And(x, y), "|": z3.Or(x, y), "^": z3.Xor(x, y)}
            return BoolV(r[op])
        if isinstance(a, (OptV, TupleV, SeqV, StructV)) and op in ("==", "!="):
            from .values import val_eq
            r = val_eq(a, b, self.N)
            return BoolV(r if op == "==" else z3.Not(r))
        if isinstance(a, LitV) and isinstance(b, LitV):
            x, y = a.value, b.value
            if op in ("==", "!=", "<", "<=", ">", ">="):
                return BoolV(z3.BoolVal({"==": x == y, "!=": x != y, "<": x < y, "<=": x <= y,
                                         ">": x > y, ">=": x >= y}[op]))
            if op in "/%" and y == 0:
                self.panic("attempt to divide by zero")
            q = abs(x) // abs(y) * (1 if (x >= 0) == (y >= 0) else -1) if op in "/%" else 0
            return LitV({"+": lambda: x + y, "-": lambda: x - y, "*": lambda: x * y, "/": lambda: q,
                         "%": lambda: x - q * y, "&": lambda: x & y, "|": lambda: x | y,
                         "^": lambda: x ^ y, "<<": lambda: x << y, ">>": lambda: x >> y}[op]())
        if op in ("<<", ">>"):
            a = self.to_int(a, RInt(32, True)) if isinstance(a, LitV) else a
            s = self.to_int(b, RInt(a.bits, False))
            s = convert_int(s, a.bits, False)
            r = a.term << s.term if op == "<<" else (a.term >> s.term if a.signed else z3.LShR(a.term, s.term))
            return IntV(r, a.bits, a.signed)
        a, b = self.int_pair(a, b)
        x, y, sg = a.term, b.term, a.signed
        if op in ("==", "!=", "<", "<=", ">", ">="):
            if sg or op in ("==", "!="):
                r = {"==": x == y, "!=": x != y, "<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op]
            else:
                r = {"<": z3.ULT(x, y), "<=": z3.ULE(x, y), ">": z3.UGT(x, y), ">=": z3.UGE(x, y)}[op]
            return BoolV(r)
        if op in "+-*" and no_overflow(op, x, y, sg):
            return IntV({"+": x + y, "-": x - y, "*": x * y}[op], a.bits, sg)
        if op in "+-*":
            ok = {"+": z3.And(z3.BVAddNoOverflow(x, y, sg), z3.BVAddNoUnderflow(x, y)) if sg else z3.BVAddNoOverflow(x, y, False),
                  "-": z3.And(z3.BVSubNoOverflow(x, y), z3.BVSubNoUnderflow(x, y, True)) if sg else z3.UGE(x, y),
                  "*": z3.And(z3.BVMulNoOverflow(x, y, sg), z3.BVMulNoUnderflow(x, y)) if sg else z3.BVMulNoOverflow(x, y, False)}[op]
            if not self.ctx.branch(ok):
                self.panic(f"attempt to {dict(zip('+-*', ['add', 'subtract', 'multiply']))[op]} with overflow")
            return IntV({"+": x + y, "-": x - y, "*": x * y}[op], a.bits, sg)
        if op in "/%":
            if not self.ctx.branch(y != 0):
                self.panic("attempt to divide by zero")
            if sg and not self.ctx.branch(z3.Not(z3.And(x == 1 << (a.bits - 1), y == -1))):
                self.panic("attempt to divide with overflow")
            if op == "/":
                return IntV(x / y if sg else z3.UDiv(x, y), a.bits, sg)
            return IntV(z3.SRem(x, y) if sg else z3.URem(x, y), a.bits, sg)
        r = {"&": x & y, "|": x | y, "^": x ^ y}[op]
        return IntV(r, a.bits, sg)

    def e_range(self, e):
        lo = self.val(self.eval(e.lo)) if e.lo is not None else LitV(0)
        hi = self.val(self.eval(e.hi)) if e.hi is not None else None
        if e.incl:
            hi = self.binop("+", hi, LitV(1))
        return ("rangeexpr", lo, hi)

    def as_range(self, r, length=None):
        if isinstance(r, RangeV):
            return r.lo, r.hi
        _, lo, hi = r
        if hi is None:
            hi = IntV(length, 64, False)
        return lo, hi

    def e_index(self, e):
        base = self.val(self.eval(e.e))
        idx = self.val(self.eval(e.idx))
        if not isinstance(base, SeqV):
            raise RustUnsupported("indexing a non-sequence")
        if isinstance(idx, (tuple, RangeV)):
            return self.subslice(base, idx)
        i = self.to_int(idx, R_USIZE)
        if not self.ctx.branch(z3.ULT(i.term, base.len)):
            self.panic("index out of bounds")
        return base.elem(i.term)

    def subslice(self, base: SeqV, r):
        lo, hi = self.as_range(r, base.len)
        lo, hi = self.to_int(lo, R_USIZE).term, self.to_int(hi, R_USIZE).term
        if not self.ctx.branch(z3.And(z3.ULE(lo, hi), z3.ULE(hi, base.len))):
            self.panic("slice index out of range")
        return SeqV(base.arr, base.off + lo, hi - lo, base.elem_bits, base.elem_signed)

    def place(self, e) -> RefV:
        """Evaluate `e` as a mutable place."""
        if e.kind == "path" and len(e.path) == 1:
            cell = self.lookup(e.path[0])
            return cell.value if isinstance(cell.value, RefV) else RefV(cell)
        if e.kind == "deref":
            r = self.eval(e.e)
            if not isinstance(r, RefV):
                raise RustUnsupported("assignment through non-reference")
            return r
        if e.kind == "field" and isinstance(e.index, str):
            base = self.place(e.e)
            return RefV(base.cell, base.idx, base.mut, base.path + (e.index,))
        if e.kind == "index":
            base = self.place(e.e)
            while isinstance(base.cell.value, RefV) and base.idx is None:
                base = base.cell.value
            seq = self.val(base)
            i = self.to_int(self.eval(e.idx), R_USIZE)
            if not self.ctx.branch(z3.ULT(i.term, seq.len)):
                self.panic("index out of bounds")
            return RefV(base.cell, i.term)
        raise RustUnsupported(f"place expression {e.kind}")

    def e_assign(self, e):
        r = self.place(e.target)
        v = self.eval(e.value)
        if e.op != "=":
            v = self.binop(e.op[:-1], self.val(r), v)
        self.write_ref(r, self.val(v))
        return UnitV()

    # ------------------------------------------------------------ merging
    def _cells(self) -> list:
        seen, stack = {}, [c for sc in self.scopes for c in sc.values()]
        while stack:
            c = stack.pop()
            if id(c) in seen:
                continue
            seen[id(c)] = c
            for r in _refs_in(c.value):
                stack.append(r.cell)
        return list(seen.values())

    def _snapshot(self):
        cells = self._cells()
        return cells, [c.value for c in cells]

    def _restore(self, snap):
        for c, v in zip(*snap):
            c.value = v

    def both_possible(self, c) -> bool:
        c = z3.simplify(c)
        return (self.ctx.merge and not z3.is_true(c) and not z3.is_false(c)
                and self.ctx.feasible(c) and self.ctx.feasible(z3.Not(c)))

    def merge_v(self, c, a, b):
        """If(c, a, b) over Rust values (raises _NoMerge when shapes differ)."""
        if a is b:
            return a
        if isinstance(a, LitV) and isinstance(b, LitV):
            if a.value == b.value:
                return a
            raise _NoMerge()
        if isinstance(a, LitV) and isinstance(b, IntV):
            a = lit_to(a, RInt(b.bits, b.signed))
        if isinstance(b, LitV) and isinstance(a, IntV):
            b = lit_to(b, RInt(a.bits, a.signed))
        if isinstance(a, IntV) and isinstance(b, IntV):
            if (a.bits, a.signed) != (b.bits, b.signed):
                raise _NoMerge()
            return a if z3.eq(a.term, b.term) else IntV(z3.If(c, a.term, b.term), a.bits, a.signed)
        if isinstance(a, BoolV) and isinstance(b, BoolV):
            return BoolV(z3.If(c, a.term, b.term))
        if isinstance(a, UnitV) and isinstance(b, UnitV):
            return a
        if isinstance(a, SeqV) and isinstance(b, SeqV):
            if a.elem_bits is None and b.elem_bits is None:
                if z3.eq(a.len, b.len):
                    return a
                raise _NoMerge()
            if a.elem_bits is None:
                a = SeqV(z3.K(BV64, z3.BitVecVal(0, b.elem_bits)), a.off, a.len, b.elem_bits, b.elem_signed, a.kind, a.cap)
            if b.elem_bits is None:
                b = SeqV(z3.K(BV64, z3.BitVecVal(0, a.elem_bits)), b.off, b.len, a.elem_bits, a.elem_signed, b.kind, b.cap)
            if a.elem_bits != b.elem_bits:
                raise _NoMerge()
            cap = None if a.cap is None or b.cap is None else z3.If(c, a.cap, b.cap)
            return SeqV(z3.If(c, a.arr, b.arr), z3.If(c, a.off, b.off), z3.If(c, a.len, b.len),
                        a.elem_bits, a.elem_signed, a.kind, cap)
        if isinstance(a, OptV) and isinstance(b, OptV):
            val = a.val if b.val is None else b.val if a.val is None else self.merge_v(c, a.val, b.val)
            return OptV(z3.If(c, a.some, b.some), val)
        if isinstance(a, ResV) and isinstance(b, ResV):
            okv = a.okv if b.okv is None else b.okv if a.okv is None else self.merge_v(c, a.okv, b.okv)
            errv = a.errv if b.errv is None else b.errv if a.errv is None else self.merge_v(c, a.errv, b.errv)
            return ResV(z3.If(c, a.ok, b.ok), okv, errv)
        if isinstance(a, TupleV) and isinstance(b, TupleV) and len(a.items) == len(b.items):
            return TupleV([self.merge_v(c, x, y) for x, y in zip(a.items, b.items)])
        if isinstance(a, StructV) and isinstance(b, StructV) and a.name == b.name:
            return StructV(a.name, {k: self.merge_v(c, a.fields[k], b.fields[k]) for k in a.fields})
        if isinstance(a, RefV) and isinstance(b, RefV) and a.cell is b.cell and a.path == b.path:
            if a.idx is None and b.idx is None:
                return a
            if a.idx is not None and b.idx is not None:
                return RefV(a.cell, z3.If(c, a.idx, b.idx), a.mut)
        raise _NoMerge()

    def speculate(self, c, then_fn, else_fn):
        """Run both sides under guards and merge all reachable state; raises _NoMerge.

        If a speculated side ends the path (panic / bound), the other side is explored by
        a replay that forks at this speculation point instead (`spec_abort` / `forced`)."""
        mode, k = self.ctx.spec_begin()
        if mode != "M":
            self.ctx.forced(c, mode)
            return self.val(then_fn() if mode else else_fn())
        snap = self._snapshot()
        cells = snap[0]
        self.ctx.push_guard(c)
        try:
            rt = then_fn()
        except (PanicSignal, BoundExceeded):
            self.ctx.spec_abort(k, True)
            raise
        finally:
            self.ctx.pop_guard()
        tv = [x.value for x in cells]
        self._restore(snap)
        self.ctx.push_guard(z3.Not(c))
        try:
            re_ = else_fn()
        except (PanicSignal, BoundExceeded):
            self.ctx.spec_abort(k, False)
            raise
        finally:
            self.ctx.pop_guard()
        ev = [x.value for x in cells]
        try:
            merged = [self.merge_v(c, a, b) for a, b in zip(tv, ev)]
            result = self.merge_v(c, self.val(rt), self.val(re_))
        except _NoMerge:
            self._restore(snap)
            raise
        for x, v in zip(cells, merged):
            x.value = v
        return result

    def guarded(self, g, fn):
        """Run `fn` only where `g` holds (merging with the unchanged state elsewhere)."""
        g = z3.simplify(g)
        if z3.is_false(g) or not self.ctx.feasible(g):
            return
        if z3.is_true(g) or not self.ctx.feasible(z3.Not(g)):
            fn()
            return
        self.speculate(g, lambda: (fn(), UnitV())[1], lambda: UnitV())

    MERGEABLE_OPS = ("map", "filter", "copied", "enumerate", "skip", "take")

    def mergeable_iter(self, it: IterV) -> bool:
        return self.ctx.merge and all(op[0] in self.MERGEABLE_OPS for op in it.ops)

    def _merged_base(self, it: IterV):
        """(item, guard) for every element. The exit test forks (linear paths, concrete
        indices); only the per-element work is merged."""
        for item in self._base_items(it):
            yield item, z3.BoolVal(True)

    def merged_iterate(self, it: IterV, consume):
        """Apply `consume(item)` to every element produced by the pipeline, merged."""
        ops = it.ops
        tmp = {}
        self.scopes.append(tmp)
        try:
            counters = []
            for i in range(len(ops)):
                tmp[f"$cnt{i}"] = Cell(IntV(u64(0), 64, False))
                counters.append(tmp[f"$cnt{i}"])

            def apply(i, item):
                if i == len(ops):
                    consume(item)
                    return
                kind, arg = ops[i][0], ops[i][1] if len(ops[i]) > 1 else None
                if kind == "map":
                    apply(i + 1, self.call_closure(arg, [item]))
                elif kind == "copied":
                    apply(i + 1, self.val(item))
                elif kind == "filter":
                    p = as_bool(self.val(self.call_closure(arg, [item])))
                    self.guarded(p, lambda: apply(i + 1, item))
                elif kind == "enumerate":
                    idx = counters[i].value
                    counters[i].value = IntV(idx.term + 1, 64, False)
                    apply(i + 1, TupleV([idx, item]))
                elif kind in ("skip", "take"):
                    n = self.to_int(arg, R_USIZE).term
                    cnt = counters[i].value
                    counters[i].value = IntV(cnt.term + 1, 64, False)
                    ok = z3.UGE(cnt.term, n) if kind == "skip" else z3.ULT(cnt.term, n)
                    self.guarded(ok, lambda: apply(i + 1, item))

            for raw, g in self._merged_base(it):
                self.guarded(g, lambda raw=raw: apply(0, raw))
        finally:
            self.scopes.pop()

    def merged_consumer(self, name, it: IterV, args, turbofish):
        """Iterator consumers as merged accumulations (None if `name` is not supported)."""
        tmp = {}
        self.scopes.append(tmp)
        cell = lambda k, v: tmp.setdefault(k, Cell(v))
        F, T = z3.BoolVal(False), z3.BoolVal(True)
        usize0 = IntV(u64(0), 64, False)
        try:
            if name in ("position", "find", "any", "all"):
                done, pos, res = cell("done", BoolV(F)), cell("pos", usize0), cell("res", OptV(F, None))

                def consume(x):
                    p = as_bool(self.val(self.call_closure(args[0], [x])))
                    hit = z3.And(z3.Not(done.value.term), p)
                    if name == "position":
                        res.value = self.merge_v(hit, OptV(T, pos.value), res.value)
                    elif name == "find":
                        res.value = self.merge_v(hit, OptV(T, self.val(x)), res.value)
                    done.value = BoolV(z3.Or(done.value.term, p if name != "all" else z3.Not(p)))
                    pos.value = IntV(pos.value.term + 1, 64, False)
                self.merged_iterate(it, consume)
                if name == "any":
                    return BoolV(done.value.term)
                if name == "all":
                    return BoolV(z3.Not(done.value.term))
                return res.value
            if name == "count":
                n = cell("n", usize0)
                self.merged_iterate(it, lambda x: setattr(n, "value", IntV(n.value.term + 1, 64, False)))
                return n.value
            if name in ("sum", "product"):
                acc = cell("acc", LitV(0 if name == "sum" else 1))
                if turbofish is not None:
                    acc.value = lit_to(acc.value, turbofish)
                op = "+" if name == "sum" else "*"
                self.merged_iterate(it, lambda x: setattr(acc, "value", self.binop(op, acc.value, x)))
                return acc.value
            if name in ("min", "max"):
                best = cell("best", OptV(F, None))

                def consume(x):
                    x = self.val(x)
                    b = best.value
                    if b.val is None:
                        best.value = OptV(T, x)
                        return
                    better = as_bool(self.binop("<" if name == "min" else ">=", x, b.val))
                    best.value = OptV(T, self.merge_v(z3.Or(z3.Not(b.some), better), x, b.val))
                self.merged_iterate(it, consume)
                return best.value
            if name == "fold":
                acc = cell("acc", self.val(args[0]))
                self.merged_iterate(it, lambda x: setattr(acc, "value", self.val(self.call_closure(args[1], [acc.value, x]))))
                return acc.value
            if name == "for_each":
                self.merged_iterate(it, lambda x: self.call_closure(args[0], [x]))
                return UnitV()
            if name == "last":
                res = cell("res", OptV(F, None))
                self.merged_iterate(it, lambda x: setattr(res, "value", OptV(T, self.val(x))))
                return res.value
            return None
        finally:
            self.scopes.pop()

    def e_if(self, e):
        c = as_bool(self.val(self.eval(e.cond)))
        if not _escapes(e.then) and not _escapes(e.els) and self.both_possible(c):
            try:
                return self.speculate(c, lambda: self.eval(e.then),
                                      lambda: self.eval(e.els) if e.els is not None else UnitV())
            except _NoMerge:
                pass
        if self.ctx.branch(c):
            return self.eval(e.then)
        return self.eval(e.els) if e.els is not None else UnitV()

    def e_iflet(self, e):
        v = self.eval(e.e)
        cond, binds = self.match_pat(e.pat, v)
        if self.ctx.branch(cond):
            self.scopes.append({n: Cell(b) for n, b in binds})
            try:
                return self.eval(e.then)
            finally:
                self.scopes.pop()
        return self.eval(e.els) if e.els is not None else UnitV()

    def e_match(self, e):
        v = self.eval(e.e)
        for pats, guard, body in e.arms:
            for pat in pats:
                cond, binds = self.match_pat(pat, v)
                if not self.ctx.branch(cond):
                    continue
                self.scopes.append({n: Cell(b) for n, b in binds})
                try:
                    if guard is not None and not self.ctx.branch(as_bool(self.val(self.eval(guard)))):
                        continue
                    return self.eval(body)
                finally:
                    self.scopes.pop()
        raise RustUnsupported("non-exhaustive match")

    def match_pat(self, p: N, v):
        """Return (z3 condition, [(name, value)])."""
        T = z3.BoolVal(True)
        if p.kind == "pwild":
            return T, []
        if p.kind == "pbind":
            return T, [(p.name, v)]
        if p.kind == "pref":
            return self.match_pat(p.p, self.val(v))
        v = self.val(v)
        if p.kind == "plit":
            x = self.to_int(v, type_of(v) or RInt(32, True))
            return x.term == p.value, []
        if p.kind == "prange":
            x = self.to_int(v, type_of(v) or RInt(32, True))
            lo, hi = z3.BitVecVal(p.lo, x.bits), z3.BitVecVal(p.hi, x.bits)
            if x.signed:
                return z3.And(lo <= x.term, x.term <= hi), []
            return z3.And(z3.ULE(lo, x.term), z3.ULE(x.term, hi)), []
        if p.kind == "pbool":
            return as_bool(v) == p.value, []
        if p.kind == "ptuple":
            conds, binds = [], []
            for sp, sv in zip(p.items, v.items):
                c, b = self.match_pat(sp, sv)
                conds.append(c)
                binds += b
            return z3.And(conds) if conds else T, binds
        if p.kind == "pctor":
            name = p.name
            if name in ("Some", "None"):
                if not isinstance(v, OptV):
                    raise RustUnsupported("Option pattern on non-Option")
                if name == "None":
                    return z3.Not(v.some), []
                if v.val is None:
                    return z3.BoolVal(False), []
                c, b = self.match_pat(p.subs[0], v.val)
                return z3.And(v.some, c), b
            if name in ("Ok", "Err"):
                if not isinstance(v, ResV):
                    raise RustUnsupported("Result pattern on non-Result")
                payload = v.okv if name == "Ok" else v.errv
                tag = v.ok if name == "Ok" else z3.Not(v.ok)
                if payload is None:
                    return z3.BoolVal(False), []
                c, b = self.match_pat(p.subs[0], payload)
                return z3.And(tag, c), b
        raise RustUnsupported(f"pattern {p.kind}")

    def e_for(self, e):
        it = self.to_iter(self.eval(e.iter))
        if self.mergeable_iter(it) and not _escapes(e.body):
            snap = self._snapshot()

            def body(item):
                _, binds = self.match_pat(e.pat, item)
                self.scopes.append({n: Cell(b) for n, b in binds})
                try:
                    self.eval(e.body)
                finally:
                    self.scopes.pop()
            try:
                self.merged_iterate(it, body)
                return UnitV()
            except _NoMerge:
                self._restore(snap)
        for item in self.iterate(it):
            _, binds = self.match_pat(e.pat, item)
            self.scopes.append({n: Cell(b) for n, b in binds})
            try:
                self.eval(e.body)
            except _Break:
                break
            except _Continue:
                pass
            finally:
                self.scopes.pop()
        return UnitV()

    def e_while(self, e):
        count = 0
        while self.ctx.branch(as_bool(self.val(self.eval(e.cond)))):
            count += 1
            self.ctx.check_loop(count)
            try:
                self.eval(e.body)
            except _Break:
                break
            except _Continue:
                pass
        return UnitV()

    def e_whilelet(self, e):
        count = 0
        while True:
            cond, binds = self.match_pat(e.pat, self.eval(e.e))
            if not self.ctx.branch(cond):
                break
            count += 1
            self.ctx.check_loop(count)
            self.scopes.append({n: Cell(b) for n, b in binds})
            try:
                self.eval(e.body)
            except _Break:
                break
            except _Continue:
                pass
            finally:
                self.scopes.pop()
        return UnitV()

    def e_loop(self, e):
        count = 0
        while True:
            count += 1
            self.ctx.check_loop(count)
            try:
                self.eval(e.body)
            except _Break:
                break
            except _Continue:
                pass
        return UnitV()

    def e_return(self, e):
        raise _Return(self.val(self.eval(e.e)) if e.e is not None else UnitV())

    def e_break(self, e):
        raise _Break()

    def e_continue(self, e):
        raise _Continue()

    def e_try(self, e):
        v = self.val(self.eval(e.e))
        if isinstance(v, OptV):
            if not self.ctx.branch(v.some):
                raise _Return(OptV(z3.BoolVal(False), None))
            return v.val
        if isinstance(v, ResV):
            if not self.ctx.branch(v.ok):
                raise _Return(ResV(z3.BoolVal(False), None, v.errv))
            return v.okv
        raise RustUnsupported("? on non-Option/Result")

    def e_field(self, e):
        v = self.val(self.eval(e.e))
        if isinstance(e.index, str):
            if not isinstance(v, StructV):
                raise RustUnsupported(f"field .{e.index} on a non-struct")
            return v.fields[e.index]
        if not isinstance(v, TupleV):
            raise RustUnsupported("field access on non-tuple")
        return v.items[e.index]

    def e_structlit(self, e):
        st = self.prog.structs.get(e.name)
        if st is None:
            raise RustUnsupported(f"unknown struct {e.name}")
        given = {n: self.val(self.eval(x)) for n, x in e.fields}
        if set(given) != {n for n, _ in st.fields}:
            raise RustUnsupported(f"{e.name} literal must initialise every field")
        return StructV(e.name, {n: self.coerce(given[n], ft) for n, ft in st.fields})

    def e_macro(self, e):
        if e.name in ("panic", "unreachable", "todo", "unimplemented"):
            self.panic(f"{e.name}!")
        if e.name in ("assert", "debug_assert"):
            if not self.ctx.branch(as_bool(self.val(self.eval(e.args[0])))):
                self.panic("assertion failed")
            return UnitV()
        if e.name in ("assert_eq", "debug_assert_eq"):
            if not self.ctx.branch(as_bool(self.binop("==", self.eval(e.args[0]), self.eval(e.args[1])))):
                self.panic("assertion failed")
            return UnitV()
        raise RustUnsupported(f"macro {e.name}!")

    def e_closure(self, e):
        captured = list(self.scopes)

        def fn(args, node=e, captured=captured):
            saved = self.scopes
            self.scopes = captured + [{}]
            try:
                for pat, a in zip(node.params, args):
                    _, binds = self.match_pat(pat, a)
                    for n, b in binds:
                        self.scopes[-1][n] = Cell(b)
                try:
                    return self.val(self.eval(node.body))
                except _Return as r:
                    return r.v
            finally:
                self.scopes = saved
        return ClosureV(lambda _ctx, args: fn(args), "<rust closure>")

    def call_closure(self, c, args):
        c = self.val(c)
        if not isinstance(c, ClosureV):
            raise RustUnsupported("calling a non-closure")
        return c.fn(self, [self.val(a) for a in args])

    def e_call(self, e):
        f = e.f
        if f.kind == "path":
            p = f.path
            name = p[-1]
            if len(p) == 1 and any(name in s for s in self.scopes):
                return self.call_closure(self.lookup(name).value, [self.eval(a) for a in e.args])
            args = [self.eval(a) for a in e.args]
            if name == "Some":
                return OptV(z3.BoolVal(True), self.val(args[0]))
            if name == "Ok":
                return ResV(z3.BoolVal(True), self.val(args[0]), None)
            if name == "Err":
                return ResV(z3.BoolVal(False), None, self.val(args[0]))
            if p[-2:] in (["Vec", "new"], ["Vec", "with_capacity"]):
                cap = self.to_int(args[0], R_USIZE).term if args else u64(0)
                return SeqV(None, u64(0), u64(0), None, None, "vec", cap)
            if name in ("min", "max") and len(args) == 2:
                return self.int_method(name, args[0], [args[1]])
            if len(p) == 1 and name in self.prog.functions:
                fn = self.prog[name]
                return self.call_fn(fn, [self.val(a) if not (isinstance(a, RefV)) else a for a in args])
            raise RustUnsupported(f"call to {'::'.join(p)}")
        return self.call_closure(self.eval(f), [self.eval(a) for a in e.args])

    # ---------------------------------------------------------- methods
    MUTATING = ("push", "pop", "swap", "iter_mut", "clear", "truncate", "reverse", "fill")

    def e_method(self, e):
        name = e.name
        if name in self.MUTATING:
            r = self.place(e.recv)
            while isinstance(r.cell.value, RefV) and r.idx is None:
                r = r.cell.value
            return self.mut_method(name, r, [self.eval(a) for a in e.args])
        recv = self.eval(e.recv)
        args = [self.eval(a) for a in e.args]
        v = self.val(recv)
        if isinstance(v, IterV) or name in ("iter", "into_iter") and isinstance(v, (SeqV, tuple, RangeV)):
            return self.iter_method(name, self.to_iter(recv), args, e.turbofish)
        if isinstance(v, SeqV):
            return self.seq_method(name, v, args)
        if isinstance(v, (IntV, LitV)):
            return self.int_method(name, v, args)
        if isinstance(v, OptV):
            return self.opt_method(name, v, args)
        if isinstance(v, ResV):
            return self.res_method(name, v, args)
        if isinstance(v, StructV) and name in ("clone", "to_owned"):
            return v
        if isinstance(v, BoolV) and name == "then_some":
            return OptV(v.term, self.val(args[0]))
        if isinstance(v, tuple) and v[0] == "rangeexpr":
            return self.iter_method(name, self.to_iter(v), args, e.turbofish)
        raise RustUnsupported(f"method .{name}() on {type(v).__name__}")

    def mut_method(self, name, r: RefV, args):
        seq = self.val(r)
        if name == "iter_mut":
            return IterV(("ref", r), [])
        if not isinstance(seq, SeqV):
            raise RustUnsupported(f".{name}() on non-sequence")
        if name == "push":
            x = self.val(args[0])
            if seq.elem_bits is None:
                t = type_of(x) or RInt(32, True)
                seq = SeqV(z3.K(BV64, z3.BitVecVal(0, t.bits)), seq.off, seq.len, t.bits, t.signed, "vec", seq.cap)
            x = self.to_int(x, RInt(seq.elem_bits, seq.elem_signed))
            new_len = seq.len + 1
            cap = new_len if seq.cap is None else z3.If(z3.UGT(new_len, seq.cap), new_len, seq.cap)
            r.cell.value = SeqV(z3.Store(seq.arr, seq.off + seq.len, x.term), seq.off, new_len,
                                seq.elem_bits, seq.elem_signed, "vec", cap)
            return UnitV()
        if name == "pop":
            if not self.ctx.branch(seq.len != 0):
                return OptV(z3.BoolVal(False), None)
            last = seq.elem(seq.len - 1)
            r.cell.value = SeqV(seq.arr, seq.off, seq.len - 1, seq.elem_bits, seq.elem_signed, seq.kind, seq.cap)
            return OptV(z3.BoolVal(True), last)
        if name == "swap":
            i, j = (self.to_int(a, R_USIZE).term for a in args)
            if not self.ctx.branch(z3.And(z3.ULT(i, seq.len), z3.ULT(j, seq.len))):
                self.panic("index out of bounds")
            a, b = seq.at(i), seq.at(j)
            arr = z3.Store(z3.Store(seq.arr, seq.off + i, b), seq.off + j, a)
            r.cell.value = SeqV(arr, seq.off, seq.len, seq.elem_bits, seq.elem_signed, seq.kind, seq.cap)
            return UnitV()
        if name == "clear":
            r.cell.value = SeqV(seq.arr, seq.off, u64(0), seq.elem_bits, seq.elem_signed, seq.kind, seq.cap)
            return UnitV()
        if name == "truncate":
            k = self.to_int(args[0], R_USIZE).term
            r.cell.value = SeqV(seq.arr, seq.off, z3.If(z3.ULT(k, seq.len), k, seq.len),
                                seq.elem_bits, seq.elem_signed, seq.kind, seq.cap)
            return UnitV()
        if name == "fill":
            x = self.to_int(args[0], RInt(seq.elem_bits, seq.elem_signed)).term
            arr = seq.arr
            for k in range(self.N):
                arr = z3.If(z3.ULT(u64(k), seq.len), z3.Store(arr, seq.off + k, x), arr)
            r.cell.value = SeqV(arr, seq.off, seq.len, seq.elem_bits, seq.elem_signed, seq.kind, seq.cap)
            return UnitV()
        raise RustUnsupported(f"method .{name}()")

    def seq_method(self, name, s: SeqV, args):
        usize = lambda t: IntV(t, 64, False)
        if name == "len":
            return usize(s.len)
        if name == "is_empty":
            return BoolV(s.len == 0)
        if name in ("to_vec", "clone", "to_owned"):
            return SeqV(s.arr, s.off, s.len, s.elem_bits, s.elem_signed, "vec", s.len)
        if name == "get":
            a = self.val(args[0])
            if isinstance(a, tuple):
                lo, hi = self.as_range(a, s.len)
                lo, hi = self.to_int(lo, R_USIZE).term, self.to_int(hi, R_USIZE).term
                ok = z3.And(z3.ULE(lo, hi), z3.ULE(hi, s.len))
                return OptV(ok, SeqV(s.arr, s.off + lo, hi - lo, s.elem_bits, s.elem_signed))
            i = self.to_int(a, R_USIZE).term
            return OptV(z3.ULT(i, s.len), s.elem(i))
        if name == "first":
            return OptV(s.len != 0, s.elem(u64(0)))
        if name == "last":
            return OptV(s.len != 0, s.elem(s.len - 1))
        if name == "contains":
            x = self.to_int(args[0], RInt(s.elem_bits, s.elem_signed)).term
            return BoolV(z3.Or([z3.And(z3.ULT(u64(k), s.len), s.at(u64(k)) == x) for k in range(self.N)]))
        if name == "split_at":
            k = self.to_int(args[0], R_USIZE).term
            if not self.ctx.branch(z3.ULE(k, s.len)):
                self.panic("mid > len")
            return TupleV([SeqV(s.arr, s.off, k, s.elem_bits, s.elem_signed),
                           SeqV(s.arr, s.off + k, s.len - k, s.elem_bits, s.elem_signed)])
        return self.iter_method(name, IterV(("seq", s), []), args, None)

    def int_method(self, name, v, args):
        v = self.val(v)
        if isinstance(v, LitV):
            other = next((self.val(a) for a in args if isinstance(self.val(a), IntV)), None)
            v = lit_to(v, type_of(other) if other is not None else RInt(32, True))
        t = RInt(v.bits, v.signed)
        x = v.term
        ys = [self.to_int(a, t).term for a in args]
        lt = (lambda a, b: a < b) if v.signed else z3.ULT
        mk = lambda term: IntV(term, v.bits, v.signed)
        if name == "min":
            return mk(z3.If(lt(ys[0], x), ys[0], x))
        if name == "max":
            return mk(z3.If(lt(x, ys[0]), ys[0], x))
        if name == "abs":
            if not self.ctx.branch(x != z3.BitVecVal(1 << (v.bits - 1), v.bits)):
                self.panic("attempt to negate with overflow")
            return mk(z3.If(x < 0, -x, x))
        if name in ("wrapping_add", "wrapping_sub", "wrapping_mul"):
            return mk({"wrapping_add": x + ys[0], "wrapping_sub": x - ys[0], "wrapping_mul": x * ys[0]}[name])
        if name == "saturating_sub":
            if not v.signed:
                return mk(z3.If(z3.UGE(x, ys[0]), x - ys[0], z3.BitVecVal(0, v.bits)))
            wide = z3.SignExt(1, x) - z3.SignExt(1, ys[0])
            lo, hi = -(1 << (v.bits - 1)), (1 << (v.bits - 1)) - 1
            return mk(z3.If(wide < lo, z3.BitVecVal(lo, v.bits), z3.If(wide > hi, z3.BitVecVal(hi, v.bits), x - ys[0])))
        if name == "saturating_add":
            if not v.signed:
                return mk(z3.If(z3.BVAddNoOverflow(x, ys[0], False), x + ys[0], z3.BitVecVal(-1, v.bits)))
            wide = z3.SignExt(1, x) + z3.SignExt(1, ys[0])
            lo, hi = -(1 << (v.bits - 1)), (1 << (v.bits - 1)) - 1
            return mk(z3.If(wide < lo, z3.BitVecVal(lo, v.bits), z3.If(wide > hi, z3.BitVecVal(hi, v.bits), x + ys[0])))
        if name in ("checked_add", "checked_sub", "checked_mul"):
            y = ys[0]
            ok = {"checked_add": z3.And(z3.BVAddNoOverflow(x, y, v.signed), z3.BVAddNoUnderflow(x, y)) if v.signed else z3.BVAddNoOverflow(x, y, False),
                  "checked_sub": z3.And(z3.BVSubNoOverflow(x, y), z3.BVSubNoUnderflow(x, y, True)) if v.signed else z3.UGE(x, y),
                  "checked_mul": z3.And(z3.BVMulNoOverflow(x, y, v.signed), z3.BVMulNoUnderflow(x, y)) if v.signed else z3.BVMulNoOverflow(x, y, False)}[name]
            return OptV(ok, mk({"checked_add": x + y, "checked_sub": x - y, "checked_mul": x * y}[name]))
        if name == "is_positive":
            return BoolV(x > 0)
        if name == "is_negative":
            return BoolV(x < 0)
        if name == "signum":
            return mk(z3.If(x > 0, z3.BitVecVal(1, v.bits), z3.If(x < 0, z3.BitVecVal(-1, v.bits), z3.BitVecVal(0, v.bits))))
        if name in ("clone",):
            return v
        raise RustUnsupported(f"integer method .{name}()")

    def opt_method(self, name, o: OptV, args):
        if name == "is_some":
            return BoolV(o.some)
        if name == "is_none":
            return BoolV(z3.Not(o.some))
        if name in ("unwrap", "expect"):
            if not self.ctx.branch(o.some):
                self.panic("called `Option::unwrap()` on a `None` value")
            return o.val
        if name == "unwrap_or":
            if self.ctx.branch(o.some):
                return o.val
            return self.val(args[0])
        if name == "map":
            if self.ctx.branch(o.some):
                return OptV(z3.BoolVal(True), self.call_closure(args[0], [o.val]))
            return OptV(z3.BoolVal(False), None)
        if name in ("copied", "cloned"):
            return o
        if name == "ok_or":
            if self.ctx.branch(o.some):
                return ResV(z3.BoolVal(True), o.val, None)
            return ResV(z3.BoolVal(False), None, self.val(args[0]))
        raise RustUnsupported(f"Option method .{name}()")

    def res_method(self, name, r: ResV, args):
        if name == "is_ok":
            return BoolV(r.ok)
        if name == "is_err":
            return BoolV(z3.Not(r.ok))
        if name in ("unwrap", "expect"):
            if not self.ctx.branch(r.ok):
                self.panic("called `Result::unwrap()` on an `Err` value")
            return r.okv
        if name == "ok":
            if self.ctx.branch(r.ok):
                return OptV(z3.BoolVal(True), r.okv)
            return OptV(z3.BoolVal(False), None)
        raise RustUnsupported(f"Result method .{name}()")

    # -------------------------------------------------------- iterators
    def to_iter(self, v) -> IterV:
        if isinstance(v, IterV):
            return v
        if isinstance(v, RefV):
            target = self.val(v)
            if isinstance(target, SeqV) and v.mut:
                r = v
                while isinstance(r.cell.value, RefV) and r.idx is None:
                    r = r.cell.value
                return IterV(("ref", r), [])
            v = target
        if isinstance(v, SeqV):
            return IterV(("seq", v), [])
        if isinstance(v, tuple) and v[0] == "rangeexpr":
            return IterV(("range", v[1], v[2]), [])
        if isinstance(v, RangeV):
            return IterV(("range", v.lo, v.hi), [])
        raise RustUnsupported(f"cannot iterate over {type(v).__name__}")

    def _base_items(self, it: IterV):
        kind = it.src[0]
        count = 0
        if kind in ("seq", "ref"):
            seq = it.src[1] if kind == "seq" else self.val(it.src[1])
            k = 0
            while self.ctx.branch(z3.ULT(u64(k), seq.len)):
                count += 1
                self.ctx.check_loop(count)
                idx = (seq.len - 1 - k) if it.rev else u64(k)
                if kind == "seq":
                    yield seq.elem(idx)
                else:
                    yield RefV(it.src[1].cell, idx)
                k += 1
        else:
            lo, hi = it.src[1], it.src[2]
            if hi is None:
                raise RustUnsupported("unbounded range iteration")
            if isinstance(lo, LitV) != isinstance(hi, LitV):
                lo, hi = self.int_pair(lo, hi)  # `0..a.len()`: the literal takes the other end's type
            k = 0
            while True:
                cur = self.binop("+", lo, LitV(k)) if not it.rev else self.binop("-", self.binop("-", hi, LitV(1)), LitV(k))
                inside = self.binop("<", cur, hi) if not it.rev else self.binop(">=", cur, lo)
                # guard against wrap-around of `hi - 1 - k` for empty ranges
                if it.rev:
                    inside = BoolV(z3.And(as_bool(inside), as_bool(self.binop("<", lo, hi))))
                if not self.ctx.branch(as_bool(inside)):
                    return
                count += 1
                self.ctx.check_loop(count)
                yield cur
                k += 1

    def iterate(self, it: IterV):
        gen = self._base_items(it)
        for op in it.ops:
            gen = self._apply_op(op, gen)
        return gen

    def _apply_op(self, op, gen):
        kind = op[0]
        if kind == "enumerate":
            for k, x in enumerate(gen):
                yield TupleV([IntV(u64(k), 64, False), x])
        elif kind == "map":
            for x in gen:
                yield self.call_closure(op[1], [x])
        elif kind == "filter":
            for x in gen:
                if self.ctx.branch(as_bool(self.call_closure(op[1], [x]))):
                    yield x
        elif kind == "skip":
            n = op[1]
            for k, x in enumerate(gen):
                if not self.ctx.branch(as_bool(self.binop("<", LitV(k), n))):
                    yield x
        elif kind == "take":
            n = op[1]
            k = 0
            while self.ctx.branch(as_bool(self.binop("<", LitV(k), n))):
                try:
                    x = next(gen)
                except StopIteration:
                    return
                yield x
                k += 1
        elif kind == "copied":
            for x in gen:
                yield self.val(x)
        elif kind == "zip":
            other = self.iterate(op[1])
            for x in gen:
                try:
                    y = next(other)
                except StopIteration:
                    return
                yield TupleV([x, y])
        else:
            raise RustUnsupported(f"iterator adapter {kind}")

    def iter_method(self, name, it: IterV, args, turbofish):
        adapters = {"enumerate", "map", "filter", "skip", "take", "copied", "cloned", "iter", "into_iter", "zip"}
        if name in adapters:
            if name in ("iter", "into_iter"):
                return it
            if name == "cloned":
                name = "copied"
            if name == "zip":
                return IterV(it.src, it.ops + [("zip", self.to_iter(args[0]))], it.rev)
            arg = self.val(args[0]) if args else None
            return IterV(it.src, it.ops + [(name, arg)], it.rev)
        if name == "rev":
            if it.ops and any(o[0] not in ("copied", "map") for o in it.ops):
                raise RustUnsupported(".rev() after index-sensitive adapters")
            return IterV(it.src, it.ops, not it.rev)
        if self.mergeable_iter(it):
            snap = self._snapshot()
            try:
                r = self.merged_consumer(name, it, args, turbofish)
                if r is not None:
                    return r
            except _NoMerge:
                self._restore(snap)
        items = self.iterate(it)
        if name == "position":
            for k, x in enumerate(items):
                if self.ctx.branch(as_bool(self.call_closure(args[0], [x]))):
                    return OptV(z3.BoolVal(True), IntV(u64(k), 64, False))
            return OptV(z3.BoolVal(False), None)
        if name == "find":
            for x in items:
                if self.ctx.branch(as_bool(self.call_closure(args[0], [x]))):
                    return OptV(z3.BoolVal(True), self.val(x))
            return OptV(z3.BoolVal(False), None)
        if name == "any":
            for x in items:
                if self.ctx.branch(as_bool(self.call_closure(args[0], [x]))):
                    return BoolV(z3.BoolVal(True))
            return BoolV(z3.BoolVal(False))
        if name == "all":
            for x in items:
                if not self.ctx.branch(as_bool(self.call_closure(args[0], [x]))):
                    return BoolV(z3.BoolVal(False))
            return BoolV(z3.BoolVal(True))
        if name == "count":
            n = sum(1 for _ in items)
            return IntV(u64(n), 64, False)
        if name in ("sum", "product"):
            acc = LitV(0 if name == "sum" else 1)
            if turbofish is not None:
                acc = lit_to(acc, turbofish)
            for x in items:
                acc = self.binop("+" if name == "sum" else "*", acc, x)
            return acc
        if name in ("min", "max"):
            best = None
            for x in items:
                x = self.val(x)
                if best is None or self.ctx.branch(as_bool(self.binop("<" if name == "min" else ">=", x, best))):
                    best = x
            return OptV(z3.BoolVal(best is not None), best)
        if name == "fold":
            acc = self.val(args[0])
            for x in items:
                acc = self.call_closure(args[1], [acc, x])
            return acc
        if name == "for_each":
            for x in items:
                self.call_closure(args[0], [x])
            return UnitV()
        if name == "last":
            last = None
            for x in items:
                last = self.val(x)
            return OptV(z3.BoolVal(last is not None), last)
        if name == "collect":
            arr, n, bits, signed = None, 0, None, None
            for x in items:
                x = self.val(x)
                if arr is None:
                    t = type_of(x) or RInt(32, True)
                    bits, signed = t.bits, t.signed
                    arr = z3.K(BV64, z3.BitVecVal(0, bits))
                arr = z3.Store(arr, u64(n), self.to_int(x, RInt(bits, signed)).term)
                n += 1
            return SeqV(arr, u64(0), u64(n), bits, signed, "vec", u64(n))
        raise RustUnsupported(f"iterator method .{name}()")


def run_rust(prog: RProgram, fname: str, args: list, ctx: PathCtx, N: int) -> Outcome:
    return RInterp(prog, ctx, N).run(fname, args)

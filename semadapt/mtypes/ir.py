"""The small language function bodies are lowered to (docs/migration_types (1).pdf §2):

    s ::= x := y | x := f(y1, ..., yn) | x := y op z | if x then s1 else s2 | while x do s
        | return x | s1; s2

plus the memory forms a source language needs (loads and stores through places, address-of,
pointer arithmetic, frees, table reads, struct literals), `x := (T) y` casts and `opaque` (a
statement the type rules cannot see). Source types appear only as values the source language
gives (`Lit.ctype`, `LFunction.ctypes`). Nested expressions get temporaries; a named variable is
*relevant* if its value can reach a `return` or an argument of a call (`relevant_vars`).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Var:
    name: str

    def __str__(self):
        return self.name


@dataclass(frozen=True)
class Lit:
    value: int
    ctype: object         # the source type of the literal

    def __str__(self):
        return str(self.value)


@dataclass(frozen=True)
class Null:
    """C's null pointer (`NULL`, `(void *)0`, or 0 where a pointer is expected)."""

    def __str__(self):
        return "NULL"


@dataclass(frozen=True)
class FunRef:
    """A project function used as a value (`h->cmp = less`, `sort(a, n, less)`): a function pointer."""
    name: str

    def __str__(self):
        return self.name


@dataclass(frozen=True)
class Str:
    """A string literal."""
    text: str

    def __str__(self):
        return self.text


@dataclass
class Stmt:
    line: int = field(default=0, kw_only=True)
    text: str = field(default="", kw_only=True)    # the source it came from


@dataclass
class Assign(Stmt):
    x: str
    y: Var | Lit

    def __str__(self):
        return f"{self.x} := {self.y}"


@dataclass
class Call(Stmt):
    x: str | None
    f: str
    args: list

    def __str__(self):
        call = f"{self.f}({', '.join(map(str, self.args))})"
        return f"{self.x} := {call}" if self.x else call


@dataclass
class ICall(Call):
    """`x := (*fp)(args)`: a call through the function pointer held by `fp` (`f` is "<indirect>")."""
    fp: Var = None

    def __str__(self):
        call = f"(*{self.fp})({', '.join(map(str, self.args))})"
        return f"{self.x} := {call}" if self.x else call


@dataclass
class Prim(Stmt):
    x: str
    op: str
    y: Var | Lit
    z: Var | Lit | None      # None: unary op (`!`, `~`, `-`)
    ctype: object            # source type of `y op z`

    def __str__(self):
        if self.z is None:
            return f"{self.x} := {self.op}{self.y}"
        return f"{self.x} := {self.y} {self.op} {self.z}"


@dataclass
class Cast(Stmt):
    x: str
    y: Var | Lit
    ctype: object
    implicit: bool = False   # an implicit source conversion that loses values (assignment, argument, return)

    def __str__(self):
        return f"{self.x} := ({self.ctype}){'?' if self.implicit else ''} {self.y}"


@dataclass
class Load(Stmt):
    """x := base[index] (step "[]"), x := *base ("*"), x := base->field ("->"), x := base.field
    ("."); with `addr`, x := &(that place) instead of its value. `ctag`: the C struct of a field."""
    x: str
    base: Var
    step: str
    field: str = ""
    index: "Var | Lit | None" = None
    addr: bool = False
    ctag: str = ""

    def __str__(self):
        return f"{self.x} := {'&' if self.addr else ''}{_place(self)}"


@dataclass
class Store(Stmt):
    """base[index] := v, *base := v, base->field := v, base.field := v."""
    base: Var
    step: str
    v: object
    field: str = ""
    index: "Var | Lit | None" = None
    ctag: str = ""
    init: bool = False       # part of an initializer (`int a[] = {...}`): construction, not a write

    def __str__(self):
        return f"{_place(self)} := {self.v}"


def _place(s) -> str:
    if s.step == "[]":
        return f"{s.base}[{s.index}]"
    if s.step == "*":
        return f"*{s.base}"
    return f"{s.base}{s.step}{s.field}"


@dataclass
class StructLit(Stmt):
    """x := S { f: v, ... } — a struct built from an initializer (a declaration's `= {...}`, a
    compound literal `(S){...}`); fields not given are zero."""
    x: str
    ctag: str
    fields: dict             # field -> atom

    def __str__(self):
        return f"{self.x} := {self.ctag} {{ " + ", ".join(f"{k}: {v}" for k, v in self.fields.items()) + " }"


@dataclass
class Free(Stmt):
    """free(y): y's value is given up (Rust: dropped), so its type must own it."""
    y: object

    def __str__(self):
        return f"free({self.y})"


@dataclass
class AddrOf(Stmt):
    """x := &y (y a variable)."""
    x: str
    y: Var

    def __str__(self):
        return f"{self.x} := &{self.y}"


@dataclass
class TableRead(Stmt):
    """x := an element of the read-only file-scope table `table` (`sigma[r][k]`): a value of its element
    type, between the table's least and greatest value; the indices are not followed."""
    x: str
    table: str
    lo: int
    hi: int

    def __str__(self):
        return f"{self.x} := an element of {self.table} ({self.lo}..{self.hi})"


@dataclass
class PtrArith(Stmt):
    """x := base + offset on a pointer (a sub-slice); `sub`: base - offset (`p - n`, `p--`, `p -= n`)."""
    x: str
    base: Var
    offset: object
    sub: bool = False

    def __str__(self):
        return f"{self.x} := {self.base} {'-' if self.sub else '+'} {self.offset}"


@dataclass
class Opaque(Stmt):
    x: str | None            # variable given an unknown value (None: a write to memory)
    reason: str

    def __str__(self):
        return f"{self.x + ' := ' if self.x else ''}opaque  /* {self.reason}: {self.text} */"


@dataclass
class If(Stmt):
    cond: Var | Lit | None
    then: list
    els: list

    def __str__(self):
        return f"if {self.cond} then ... else ..."


@dataclass
class While(Stmt):
    cond: Var | Lit | None
    body: list

    def __str__(self):
        return f"while {self.cond} do ..."


@dataclass
class Return(Stmt):
    y: Var | Lit | None

    def __str__(self):
        return f"return {self.y}" if self.y is not None else "return"


@dataclass
class LFunction:
    name: str
    params: list              # [(name, source type)]
    ret: object
    body: list                # [Stmt]
    ctypes: dict              # variable (named or temporary) -> source type
    temps: set                # temporaries
    relevant: set             # relevant named locals (not parameters)
    external_calls: list = field(default_factory=list)   # [(callee, line, text)]
    opaque: list = field(default_factory=list)            # [Opaque]
    has_body: bool = True     # False: only declared (a header prototype); its Σ is still a slot
    texts: dict = field(default_factory=dict)   # temporary -> the source expression it holds
    public: bool = False      # declared (non-static) in a project header: globally visible

    def walk(self, body=None):
        for s in (self.body if body is None else body):
            yield s
            if isinstance(s, If):
                yield from self.walk(s.then)
                yield from self.walk(s.els)
            elif isinstance(s, While):
                yield from self.walk(s.body)


def _cond(c) -> str:
    return "<opaque>" if c is None else str(c)


def render(body: list, indent: str = "  ") -> str:
    out = []
    for s in body:
        if isinstance(s, If):
            out.append(f"{indent}if {_cond(s.cond)} then")
            out.append(render(s.then, indent + "  "))
            if s.els:
                out.append(f"{indent}else")
                out.append(render(s.els, indent + "  "))
        elif isinstance(s, While):
            out.append(f"{indent}while {_cond(s.cond)} do")
            out.append(render(s.body, indent + "  "))
        else:
            out.append(f"{indent}{s}")
    return "\n".join(l for l in out if l)


def _uses(a) -> set:
    return {a.name} if isinstance(a, Var) else set()


def relevant_vars(fn: LFunction, with_params: bool = False) -> set:
    """Named variables whose value can reach a `return` or a project call argument (locals only,
    unless `with_params`)."""
    deps: dict = {}
    roots: set = set()
    for s in fn.walk():
        if isinstance(s, Assign):
            deps.setdefault(s.x, set()).update(_uses(s.y))
        elif isinstance(s, Prim):
            deps.setdefault(s.x, set()).update(_uses(s.y) | _uses(s.z))
        elif isinstance(s, Cast):
            deps.setdefault(s.x, set()).update(_uses(s.y))
        elif isinstance(s, Load):
            deps.setdefault(s.x, set()).update(_uses(s.base) | _uses(s.index))
        elif isinstance(s, AddrOf):
            deps.setdefault(s.x, set()).update(_uses(s.y))
        elif isinstance(s, PtrArith):
            deps.setdefault(s.x, set()).update(_uses(s.base) | _uses(s.offset))
        elif isinstance(s, Store):
            # a value written to memory reaches the caller (through the pointer), so it is typed
            roots |= _uses(s.v) | _uses(s.base) | _uses(s.index)
        elif isinstance(s, Free):
            roots |= _uses(s.y)
        elif isinstance(s, StructLit):
            deps.setdefault(s.x, set()).update(*[_uses(v) for v in s.fields.values()] or [set()])
            roots |= set().union(*[_uses(v) for v in s.fields.values()] or [set()])
        elif isinstance(s, Call):
            for a in s.args:
                roots |= _uses(a)
            if isinstance(s, ICall):
                roots |= _uses(s.fp)
        elif isinstance(s, Return):
            roots |= _uses(s.y)
    seen, todo = set(), list(roots)
    while todo:
        v = todo.pop()
        if v in seen:
            continue
        seen.add(v)
        todo += deps.get(v, ())
    params = set() if with_params else {n for n, _ in fn.params}
    return {v for v in seen if v not in fn.temps and v not in params}

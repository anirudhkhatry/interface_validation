"""Step 1 (Extract): lower C function bodies to the small language of the note (§2)

    s ::= x := y | x := f(y1, ..., yn) | x := y op z | if x then s1 else s2 | while x do s
        | return x | s1; s2

plus two forms the rules ignore, kept so nothing is dropped silently: `x := (T) y` (a cast: x gets
⌈T⌉, no constraint on y; written `(T)?` when it is C's implicit conversion at an assignment,
argument or return that can change the value, which the Rust code must spell as `as`) and `opaque` (a statement the type rules cannot see: memory, fields,
external calls; its sub-expressions are still lowered, so the calls inside are checked).

Nested expressions get temporaries `_t1, _t2, ...`; their migration types are *derived* (from the
operands or the callee), never proposed. A named variable is *relevant* if its value can reach a
`return` or an argument of a call to a project function.
"""
from __future__ import annotations

import re

from dataclasses import dataclass, field

from pycparser import c_ast, c_generator

from ..cfront import (CFunction, CProgram, CUnsupported, _parse_int_const, arith_conv, ctype_of,
                      promote, sizeof_type)
from ..types import C_CHAR, C_INT, C_SIZE, CFloat, CFunPtr, CInt, CPtr, CStruct, CVoid, Type
from .core import c_bits, c_bounds
from .config import current as _config

_GEN = c_generator.CGenerator()


def c_text(node) -> str:
    try:
        return _GEN.visit(node)
    except Exception:
        return type(node).__name__


# ------------------------------------------------------------------ the small language


@dataclass(frozen=True)
class Var:
    name: str

    def __str__(self):
        return self.name


@dataclass(frozen=True)
class Lit:
    value: int
    ctype: CInt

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
    text: str = field(default="", kw_only=True)    # the C it came from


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
    ctype: Type              # C type of `y op z`

    def __str__(self):
        if self.z is None:
            return f"{self.x} := {self.op}{self.y}"
        return f"{self.x} := {self.y} {self.op} {self.z}"


@dataclass
class Cast(Stmt):
    x: str
    y: Var | Lit
    ctype: Type
    implicit: bool = False   # a C conversion that loses values (assignment, argument, return)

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
    params: list              # [(name, C Type)]
    ret: Type
    body: list                # [Stmt]
    ctypes: dict              # variable (named or temporary) -> C type
    temps: set                # temporaries
    relevant: set             # relevant named locals (not parameters)
    external_calls: list = field(default_factory=list)   # [(callee, line, text)]
    opaque: list = field(default_factory=list)            # [Opaque]
    has_body: bool = True     # False: only declared (a header prototype); its Σ is still a slot
    texts: dict = field(default_factory=dict)   # temporary -> the C expression it holds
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


# ------------------------------------------------------------------ lowering

_BINOPS = {"+", "-", "*", "/", "%", "<<", ">>", "&", "|", "^", "<", "<=", ">", ">=", "==", "!=",
           "&&", "||"}
_COMPARE = {"<", "<=", ">", ">=", "==", "!=", "&&", "||"}
_PTRDIFF = CInt(64, True)          # ptrdiff_t, the type of a pointer difference
_FOLD = {"+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b,
         "/": lambda a, b: int(a / b), "%": lambda a, b: a - int(a / b) * b,
         "<<": lambda a, b: a << b, ">>": lambda a, b: a >> b,
         "&": lambda a, b: a & b, "|": lambda a, b: a | b, "^": lambda a, b: a ^ b}


class _Lowerer:
    def __init__(self, prog: CProgram, fn: CFunction):
        self.prog, self.fn = prog, fn
        self.ctypes = {n: t for n, t in fn.params}
        self.scopes = [{n: n for n, _ in fn.params}]
        self.temps: set = set()
        self.n = 0
        self.external: list = []
        self.opaque: list = []
        self.texts: dict = {}        # temporary -> the C expression it holds (for messages)

    # -- names
    def temp(self, t: Type | None) -> str:
        self.n += 1
        name = f"_t{self.n}"
        self.temps.add(name)
        if t is not None:
            self.ctypes[name] = t
        return name

    def lookup(self, name: str) -> str | None:
        for sc in reversed(self.scopes):
            if name in sc:
                return sc[name]
        return None

    def declare(self, name: str, t: Type) -> str:
        unique, k = name, 1
        while unique in self.ctypes:
            k += 1
            unique = f"{name}_{k}"
        self.scopes[-1][name] = unique
        self.ctypes[unique] = t
        return unique

    def cty(self, a) -> Type | None:
        if isinstance(a, Lit):
            return a.ctype
        if isinstance(a, Null):
            return CPtr(CVoid())
        if isinstance(a, Str):
            return CPtr(C_CHAR)
        if isinstance(a, Var):
            return self.ctypes.get(a.name)
        if isinstance(a, FunRef):
            fn = self.prog.functions.get(a.name) or self.prog.prototypes.get(a.name)
            return CFunPtr(fn.ret, tuple(t for _, t in fn.params)) if fn is not None else None
        return None

    def _opaque(self, out, node, reason, x=None):
        s = Opaque(x, reason, line=_line(node), text=c_text(node))
        out.append(s)
        self.opaque.append(s)

    # -- expressions: return an atom (Var/Lit) or None for a value the rules cannot see
    def expr(self, e, out: list, dest: str | None = None):
        line, text = _line(e), c_text(e)

        def into(stmt_of, t):
            x = dest or self.temp(t)
            self.texts.setdefault(x, text)
            out.append(stmt_of(x))
            return Var(x)

        if isinstance(e, c_ast.Constant):
            if e.type in ("int", "char", "unsigned int", "long int", "long long int",
                          "unsigned long int", "unsigned long long int") or e.type.endswith("int"):
                v, t = _parse_int_const(e.value)
                return self._atom_to(Lit(v, t), dest, out, line, text)
            if e.type == "string":
                return self._atom_to(Str(e.value), dest, out, line, text)
            if e.type in ("double", "float", "long double"):
                lit = _float_const(e.value)
                if lit is not None:
                    return self._atom_to(lit, dest, out, line, text)
            return self._none(dest, out, e, "non-integer constant")
        if isinstance(e, c_ast.ID):
            if e.name in self.prog.enums:
                return self._atom_to(Lit(self.prog.enums[e.name], C_INT), dest, out, line, text)
            if e.name in self.prog.consts:
                v, t = self.prog.consts[e.name]
                return self._atom_to(Lit(v, t), dest, out, line, text)
            local = self.lookup(e.name)
            if local is None and (e.name in self.prog.functions or e.name in self.prog.prototypes):
                return self._atom_to(FunRef(e.name), dest, out, line, text)
            if local is None:
                return self._none(dest, out, e, "global variable")
            return self._atom_to(Var(local), dest, out, line, text)
        if isinstance(e, c_ast.BinaryOp) and e.op in _BINOPS:
            y = self.expr(e.left, out)
            z = self.expr(e.right, out)
            if y is None or z is None:
                return self._none(dest, out, e, "operand the types cannot see")
            ty, tz = self.cty(y), self.cty(z)
            if isinstance(ty, CPtr) or isinstance(tz, CPtr):
                if e.op in ("==", "!=") or (e.op in _COMPARE and isinstance(ty, CPtr) and isinstance(tz, CPtr)):
                    if isinstance(ty, CPtr) and isinstance(z, Lit) and z.value == 0:
                        z = Null()
                    if isinstance(tz, CPtr) and isinstance(y, Lit) and y.value == 0:
                        y = Null()
                    return into(lambda x: Prim(x, e.op, y, z, C_INT, line=line, text=text), C_INT)
                if e.op in ("+", "-") and isinstance(ty, CPtr) and isinstance(tz, CInt) and isinstance(y, Var):
                    return into(lambda x: PtrArith(x, y, z, e.op == "-" and _config().generics, line=line, text=text), ty)
                if e.op == "-" and isinstance(ty, CPtr) and isinstance(tz, CPtr) and isinstance(y, Var) \
                        and isinstance(z, Var) and _config().array_pointers:
                    # pointer difference: the number of elements between two pointers into one array
                    return into(lambda x: Prim(x, "-", y, z, _PTRDIFF, line=line, text=text), _PTRDIFF)
                return self._none(dest, out, e, "pointer operation")
            if (isinstance(ty, CFloat) or isinstance(tz, CFloat)) and isinstance(ty, (CInt, CFloat)) \
                    and isinstance(tz, (CInt, CFloat)) and e.op in ("+", "-", "*", "/") + tuple(_COMPARE):
                # floating-point arithmetic: C converts the integer operand (`x * 2`); Rust does not
                t = C_INT if e.op in _COMPARE else _float_conv(ty, tz)
                return into(lambda x: Prim(x, e.op, y, z, t, line=line, text=text), t)
            if not (isinstance(ty, CInt) and isinstance(tz, CInt)):
                return self._none(dest, out, e, "non-integer operation")
            if isinstance(y, Lit) and isinstance(z, Lit) and e.op in _FOLD:
                # a constant expression (`1 << 16`, `0xFF & 7`): a literal, as for Rust's inference
                t = promote(ty) if e.op in ("<<", ">>") else arith_conv(ty, tz)
                try:
                    v = _wrap_to(_FOLD[e.op](y.value, z.value), t)
                    return self._atom_to(Lit(v, t), dest, out, line, text)
                except (ZeroDivisionError, ValueError, OverflowError):
                    pass
            if e.op in _COMPARE:
                t = C_INT
            elif e.op in ("<<", ">>"):
                t = promote(ty)
            else:
                t = arith_conv(ty, tz)
            return into(lambda x: Prim(x, e.op, y, z, t, line=line, text=text), t)
        if isinstance(e, c_ast.UnaryOp):
            if e.op in ("p++", "p--", "++", "--"):
                op = "+" if "+" in e.op else "-"
                pl = self.place(e.expr, out)
                if pl is not None:                      # a[i]++, p->n--: load, add, store
                    tmp = self.temp(pl["ctype"])
                    out.append(Load(tmp, line=line, text=text, **_load_args(pl)))
                    res = self.temp(promote(pl["ctype"]) if isinstance(pl["ctype"], CInt) else pl["ctype"])
                    if isinstance(pl["ctype"], CInt):
                        out.append(Prim(res, op, Var(tmp), Lit(1, C_INT), promote(pl["ctype"]), line=line, text=text))
                        v = self.convert(Var(res), pl["ctype"], out, line, text)
                    else:
                        out.append(PtrArith(res, Var(tmp), Lit(1, C_INT), op == "-" and _config().generics, line=line, text=text))
                        v = Var(res)
                    out.append(Store(v=v, line=line, text=text, **_store_args(pl)))
                    return self._atom_to(Var(tmp), dest, out, line, text) if dest else Var(tmp)
                x = self.expr(e.expr, out)
                if not isinstance(x, Var):
                    return self._none(dest, out, e, "increment of memory")
                t = self.ctypes.get(x.name)
                if isinstance(t, CPtr):
                    out.append(PtrArith(x.name, x, Lit(1, C_INT), op == "-" and _config().generics, line=line, text=text))
                else:
                    out.append(Prim(x.name, op, x, Lit(1, C_INT), t, line=line, text=text))
                return self._atom_to(x, dest, out, line, text) if dest else x
            if e.op == "!":
                y = self.expr(e.expr, out)
                if y is not None and isinstance(self.cty(y), CPtr):   # !p is p == NULL
                    return into(lambda x: Prim(x, "==", y, Null(), C_INT, line=line, text=text), C_INT)
                if y is None or not isinstance(self.cty(y), CInt):
                    return self._none(dest, out, e, "operand the types cannot see")
                ty = self.cty(y)
                if not ty.boolean:      # C's `!x` on an integer is `x == 0`
                    return into(lambda x: Prim(x, "==", y, Lit(0, C_INT), C_INT, line=line, text=text), C_INT)
                return into(lambda x: Prim(x, "!", y, None, ty, line=line, text=text), ty)
            if e.op in ("*",):
                pl = self.place(e, out)
                if pl is None:
                    return self._none(dest, out, e, "`*` (memory)")
                return into(lambda x: Load(x, line=line, text=text, **_load_args(pl)), pl["ctype"])
            if e.op == "&":
                if isinstance(e.expr, c_ast.ID) and self.lookup(e.expr.name) is None and \
                        (e.expr.name in self.prog.functions or e.expr.name in self.prog.prototypes):
                    return self._atom_to(FunRef(e.expr.name), dest, out, line, text)     # `&less`
                if isinstance(e.expr, c_ast.ID) and self.lookup(e.expr.name) is not None:
                    y = Var(self.lookup(e.expr.name))
                    t = self.ctypes.get(y.name)
                    return into(lambda x: AddrOf(x, y, line=line, text=text), CPtr(t) if t is not None else None)
                pl = self.place(e.expr, out)
                if pl is None:
                    return self._none(dest, out, e, "`&` (memory)")
                return into(lambda x: Load(x, line=line, text=text, addr=True, **_load_args(pl)),
                            CPtr(pl["ctype"]) if pl["ctype"] is not None else None)
            if e.op in ("-", "~", "!", "+"):
                y = self.expr(e.expr, out)
                if y is not None and isinstance(self.cty(y), CFloat) and e.op in ("-", "+"):
                    if e.op == "+":
                        return self._atom_to(y, dest, out, line, text)
                    if isinstance(y, Lit):
                        return self._atom_to(Lit(-y.value, y.ctype), dest, out, line, text)
                    t = self.cty(y)
                    return into(lambda x: Prim(x, "-", y, None, t, line=line, text=text), t)
                if y is None or not isinstance(self.cty(y), CInt):
                    return self._none(dest, out, e, "operand the types cannot see")
                if e.op == "+":
                    return self._atom_to(y, dest, out, line, text)
                ty = self.cty(y)
                if e.op == "-" and isinstance(y, Lit):
                    return self._atom_to(Lit(-y.value, promote(y.ctype)), dest, out, line, text)
                if e.op == "~" and isinstance(y, Lit):
                    t = promote(y.ctype)
                    return self._atom_to(Lit(_wrap_to(~y.value, t), t), dest, out, line, text)
                if e.op == "!" and not ty.boolean:
                    # C's `!x` on an integer is `x == 0`
                    return into(lambda x: Prim(x, "==", y, Lit(0, C_INT), C_INT, line=line, text=text), C_INT)
                if e.op == "-":
                    t = promote(ty)
                    return into(lambda x: Prim(x, "-", Lit(0, C_INT), y, t, line=line, text=text), t)
                t = ty if e.op == "!" else promote(ty)
                return into(lambda x: Prim(x, e.op, y, None, t, line=line, text=text), t)
            if e.op == "sizeof":
                # a size_t constant; its exact value (no padding is modelled) does not matter to
                # the types, only that it is a literal of type size_t
                try:
                    t = (ctype_of(e.expr, self.prog.tenv) if isinstance(e.expr, c_ast.Typename)
                         else self.cty(self.expr(e.expr, [])))
                    if t is None or isinstance(t, CPtr) and not isinstance(e.expr, c_ast.Typename):
                        raise CUnsupported("sizeof of an array or unknown expression")
                    return self._atom_to(Lit(sizeof_type(t), C_SIZE), dest, out, line, text)
                except CUnsupported:
                    return self._none(dest, out, e, "sizeof")
            self.expr(e.expr, out)
            return self._none(dest, out, e, f"`{e.op}` (memory)")
        if isinstance(e, c_ast.Cast):
            y = self.expr(e.expr, out)
            try:
                t = ctype_of(e.to_type, self.prog.tenv)
            except CUnsupported:
                return self._none(dest, out, e, "cast to an unsupported type")
            if isinstance(t, CPtr) and (isinstance(y, Null) or isinstance(y, Lit) and y.value == 0):
                return self._atom_to(Null(), dest, out, line, text)       # NULL is ((void *)0)
            if isinstance(t, CPtr):
                return self._none(dest, out, e, "pointer cast")
            if (y is not None and isinstance(t, (CInt, CFloat)) and isinstance(self.cty(y), (CInt, CFloat))
                    and (isinstance(t, CFloat) or isinstance(self.cty(y), CFloat))):
                if isinstance(y, Lit):
                    return self._atom_to(_lit_as(y, t), dest, out, line, text)
                return into(lambda x: Cast(x, y, t, line=line, text=text), t)
            if y is None or not isinstance(t, CInt) or not isinstance(self.cty(y), CInt):
                return self._none(dest, out, e, "non-integer cast")
            return into(lambda x: Cast(x, y, t, line=line, text=text), t)
        if isinstance(e, c_ast.FuncCall):
            return self.call(e, out, dest)
        if isinstance(e, c_ast.Assignment):
            v = self.assignment(e, out)
            tgt = self.expr(e.lvalue, []) if isinstance(e.lvalue, c_ast.ID) else v
            return self._atom_to(tgt, dest, out, line, text) if tgt is not None else self._none(dest, out, e, "assignment to memory")
        if isinstance(e, c_ast.TernaryOp):
            c = self.expr(e.cond, out)
            a_out, b_out = [], []
            a = self.expr(e.iftrue, a_out)
            b = self.expr(e.iffalse, b_out)
            ta, tb = self.cty(a), self.cty(b)
            x = dest or self.temp(arith_conv(ta, tb) if isinstance(ta, CInt) and isinstance(tb, CInt) else None)
            for branch, v, node in ((a_out, a, e.iftrue), (b_out, b, e.iffalse)):
                if v is None:
                    self._opaque(branch, node, "value the types cannot see", x)
                else:
                    branch.append(Assign(x, v, line=line, text=c_text(node)))
            out.append(If(c, a_out, b_out, line=line, text=text))
            return Var(x)
        if isinstance(e, c_ast.CompoundLiteral) and isinstance(e.init, c_ast.InitList):
            try:
                t = ctype_of(e.type, self.prog.tenv)
            except CUnsupported:
                t = None
            if isinstance(t, CStruct):
                x = dest or self.temp(t)
                self.texts.setdefault(x, text)
                self.struct_init(x, t, e.init, out, e)
                return Var(x)
        if isinstance(e, c_ast.ExprList):
            last = None
            for sub in e.exprs:
                last = self.expr(sub, out)
            return self._atom_to(last, dest, out, line, text) if last is not None else None
        if isinstance(e, c_ast.ArrayRef):
            tab = self.table_read(e, out) if _config().const_tables else None
            if tab is not None:
                table, elem = tab
                lo, hi = min(table.values, default=0), max(table.values, default=0)
                return into(lambda x: TableRead(x, table.name, lo, hi, line=line, text=text), elem)
        if isinstance(e, (c_ast.ArrayRef, c_ast.StructRef)):
            pl = self.place(e, out)
            if pl is not None:
                return into(lambda x: Load(x, line=line, text=text, **_load_args(pl)), pl["ctype"])
        # memory, fields, strings, ...: lower the parts for the calls inside (not a field's name,
        # nor a designator's, which are not expressions)
        if isinstance(e, c_ast.StructRef):
            children = [e.name]
        elif isinstance(e, c_ast.NamedInitializer):
            children = [e.expr]
        else:
            children = [c for _, c in e.children()]
        for child in children:
            if isinstance(child, c_ast.Node) and not isinstance(child, (c_ast.Typename, c_ast.Decl)):
                self.expr(child, out)
        what = {"ArrayRef": "array access", "StructRef": "field access"}.get(type(e).__name__,
                                                                            type(e).__name__)
        return self._none(dest, out, e, what)

    def table_read(self, e, out: list):
        """`t[i]` / `t[i][j]` with t a read-only file-scope table of integers indexed in every
        dimension (not shadowed by a local): (CTable, element C type); the indices are lowered for
        what they compute. Else None."""
        idx, n = [], e
        while isinstance(n, c_ast.ArrayRef):
            idx.insert(0, n.subscript)
            n = n.name
        if not isinstance(n, c_ast.ID) or self.lookup(n.name) is not None:
            return None
        nd = getattr(self.prog, "nd_tables", {}) or {}
        table = nd.get(n.name) or self.prog.tables.get(n.name)
        if table is None or len(idx) != max(1, len(table.dims)):
            return None
        for i in idx:
            self.expr(i, out)
        return table, table.elem

    def place(self, e, out: list):
        """A memory place `a[i]`, `*p`, `p->f`, `s.f` whose base is a variable (nested places go
        through temporaries): {base, step, field, index, ctag, ctype} or None."""
        if isinstance(e, c_ast.ArrayRef):
            base = self.expr(e.name, out)
            index = self.expr(e.subscript, out)
            tb = self.cty(base)
            if not isinstance(base, Var) or not isinstance(tb, CPtr) or index is None:
                return None
            return {"base": base, "step": "[]", "index": index, "ctype": tb.elem}
        if isinstance(e, c_ast.UnaryOp) and e.op == "*":
            base = self.expr(e.expr, out)
            tb = self.cty(base)
            if not isinstance(base, Var) or not isinstance(tb, CPtr):
                return None
            return {"base": base, "step": "*", "ctype": tb.elem}
        if isinstance(e, c_ast.StructRef):
            base = self.expr(e.name, out)
            tb = self.cty(base)
            st = tb.elem if e.type == "->" and isinstance(tb, CPtr) else tb if e.type == "." else None
            if not isinstance(base, Var) or not isinstance(st, CStruct):
                return None
            try:
                ft = st.field(e.field.name)
            except KeyError:
                return None
            return {"base": base, "step": e.type, "field": e.field.name, "ctag": struct_key(st), "ctype": ft}
        return None

    def struct_init(self, x: str, st: CStruct, init: c_ast.InitList, out: list, node):
        """x := S { ... } from a C initializer list (positional or designated `.f = v`)."""
        fields, names = {}, [n for n, _ in st.fields]
        pos = 0
        for item in init.exprs:
            if isinstance(item, c_ast.NamedInitializer):
                if len(item.name) != 1 or not isinstance(item.name[0], c_ast.ID):
                    self.expr(item.expr, out)
                    continue
                fname, sub = item.name[0].name, item.expr
                pos = names.index(fname) + 1 if fname in names else pos
            else:
                if pos >= len(names):
                    break
                fname, sub = names[pos], item
                pos += 1
            if isinstance(sub, c_ast.InitList):
                continue                     # a nested aggregate: not followed
            v = self.expr(sub, out)
            if v is None:
                continue
            ft = st.field(fname)
            if isinstance(ft, CPtr) and isinstance(v, Lit) and v.value == 0:
                v = Null()
            fields[fname] = self.convert(v, ft, out, _line(node), c_text(sub))
        out.append(StructLit(x, struct_key(st), fields, line=_line(node), text=c_text(node)))

    def convert(self, a, to: Type, out: list, line: int, text: str):
        """C's implicit conversion of atom `a` to type `to`: folded for a literal, an explicit
        `Cast` when it can change the value, nothing when it preserves every value."""
        frm = self.cty(a)
        if _float_change(frm, to):
            if isinstance(a, Lit):
                return _lit_as(a, to)
            x = self.temp(to)
            out.append(Cast(x, a, to, implicit=True, line=line, text=text))
            return Var(x)
        if not (isinstance(frm, CInt) and isinstance(to, CInt)) or not _lossy(frm, to):
            return a
        if isinstance(a, Lit):
            return Lit(_wrap_to(a.value, to), to)
        x = self.temp(to)
        out.append(Cast(x, a, to, implicit=True, line=line, text=text))
        return Var(x)

    def store(self, x: str, e, out: list):
        """x := e, with C's conversion to x's type; the last temporary is renamed to x
        (so `int k = pos + 1` lowers to `k := pos + 1`)."""
        line, text = _line(e), c_text(e)
        n = len(out)
        a = self.expr(e, out)
        self.finish(x, a, out, n, e, line, text)

    def finish(self, x, a, out, n, node, line, text):
        if a is None:
            self._opaque(out, node, "value the types cannot see", x)
            return
        tx, ta = self.ctypes.get(x), self.cty(a)
        if isinstance(tx, CPtr) and isinstance(a, Lit) and a.value == 0:
            a = Null()
        if _float_change(ta, tx):
            if isinstance(a, Lit):
                a = _lit_as(a, tx)
            else:
                out.append(Cast(x, a, tx, implicit=True, line=line, text=text))
                return
        if isinstance(tx, CInt) and isinstance(ta, CInt) and _lossy(ta, tx):
            if isinstance(a, Lit):
                a = Lit(_wrap_to(a.value, tx), tx)
            else:
                out.append(Cast(x, a, tx, implicit=True, line=line, text=text))
                return
        last = out[-1] if len(out) > n else None
        if (isinstance(a, Var) and a.name in self.temps and last is not None
                and isinstance(last, (Prim, Call, Cast, Load, AddrOf, PtrArith, StructLit)) and last.x == a.name):
            last.x = x
            self.temps.discard(a.name)
            self.ctypes.pop(a.name, None)
            return
        out.append(Assign(x, a, line=line, text=text))

    def _atom_to(self, a, dest, out, line, text):
        if dest is None or a is None:
            return a
        out.append(Assign(dest, a, line=line, text=text))
        return Var(dest)

    def _none(self, dest, out, node, reason):
        if dest is not None:
            self._opaque(out, node, reason, dest)
        return None

    def call(self, e: c_ast.FuncCall, out: list, dest: str | None):
        line, text = _line(e), c_text(e)
        arg_nodes = e.args.exprs if e.args else []
        args = [self.expr(a, out) for a in arg_nodes]
        name = e.name.name if isinstance(e.name, c_ast.ID) else None
        callee = (self.prog.functions.get(name) or self.prog.prototypes.get(name)) if name else None
        if callee is None or self.lookup(name) is not None:
            ic = self.indirect_call(e, args, arg_nodes, out, dest)
            if ic is not False:
                return ic
            self.external.append((name or c_text(e.name), line, text))
            if name == "free" and len(args) == 1 and isinstance(args[0], Var):
                out.append(Free(args[0], line=line, text=text))
            return self._none(dest, out, e, f"call to external {name or 'function pointer'}")
        args = [self.convert(a, callee.params[i][1], out, line, c_text(arg_nodes[i]))
                if a is not None and i < len(callee.params) else a for i, a in enumerate(args)]
        if any(a is None for a in args):
            # an argument the types cannot see: keep the call, mark that argument opaque
            for i, a in enumerate(args):
                if a is None:
                    tmp = self.temp(callee.params[i][1] if i < len(callee.params) else None)
                    self._opaque(out, e, f"argument {i + 1} the types cannot see", tmp)
                    args[i] = Var(tmp)
        if not isinstance(callee.ret, CVoid) or dest is not None:
            x = dest or self.temp(callee.ret)
        else:
            x = None
        out.append(Call(x, name, args, line=line, text=text))
        return Var(x) if x else None

    def indirect_call(self, e: c_ast.FuncCall, args: list, arg_nodes: list, out: list, dest):
        """A call through a function pointer (`h->cmp(a, b)`, `(*f)(x)`, `cb(x)` with a pointer
        parameter cb): an ICall. False if the callee is not a function pointer the types can see."""
        line, text = _line(e), c_text(e)
        node = e.name
        if isinstance(node, c_ast.UnaryOp) and node.op == "*":
            node = node.expr                              # (*fp)(x) is fp(x)
        fp = self.expr(node, out)
        ft = self.cty(fp)
        if isinstance(ft, CPtr) and isinstance(ft.elem, CFunPtr):
            ft = ft.elem
        if not isinstance(fp, Var) or not isinstance(ft, CFunPtr):
            return False
        args = [self.convert(a, ft.params[i], out, line, c_text(arg_nodes[i]))
                if a is not None and i < len(ft.params) else a for i, a in enumerate(args)]
        for i, a in enumerate(args):
            if a is None:
                tmp = self.temp(ft.params[i] if i < len(ft.params) else None)
                self._opaque(out, e, f"argument {i + 1} the types cannot see", tmp)
                args[i] = Var(tmp)
        x = dest or (self.temp(ft.ret) if not isinstance(ft.ret, CVoid) else None)
        out.append(ICall(x, "<indirect>", args, fp=fp, line=line, text=text))
        return Var(x) if x else None

    def assignment(self, e: c_ast.Assignment, out: list):
        """Lower an assignment; returns the stored atom for a write to memory (the value of the
        assignment expression), else None."""
        line, text = _line(e), c_text(e)
        if not isinstance(e.lvalue, c_ast.ID):
            pl = self.place(e.lvalue, out)
            if pl is not None:
                v = self.expr(e.rvalue, out)
                if e.op != "=" and v is not None and _compound_type(pl["ctype"], self.cty(v), e.op[:-1]) is not None:
                    # `a[i] op= v`, `p->f op= v`: load, operate, store (integers and floats alike)
                    cur = self.temp(pl["ctype"])
                    out.append(Load(cur, line=line, text=text, **_load_args(pl)))
                    t = _compound_type(pl["ctype"], self.cty(v), e.op[:-1])
                    res = self.temp(t)
                    out.append(Prim(res, e.op[:-1], Var(cur), v, t, line=line, text=text))
                    v = Var(res)
                elif e.op != "=":
                    v = None
                if v is None:
                    # the stored value is opaque (malloc, a global, ...), but the place is not:
                    # it must still be writable
                    self._opaque(out, e, "stored value the types cannot see")
                    out.append(Store(v=None, line=line, text=text, **_store_args(pl)))
                    return None
                if isinstance(pl["ctype"], CPtr) and isinstance(v, Lit) and v.value == 0:
                    v = Null()
                v = self.convert(v, pl["ctype"], out, line, text)
                out.append(Store(v=v, line=line, text=text, **_store_args(pl)))
                return v
        if not isinstance(e.lvalue, c_ast.ID) or self.lookup(e.lvalue.name) is None:
            self.expr(e.rvalue, out)
            if not isinstance(e.lvalue, c_ast.ID):
                self.expr(e.lvalue, out)
            self._opaque(out, e, "write to memory or a global")
            return None
        x = self.lookup(e.lvalue.name)
        if e.op == "=":
            self.store(x, e.rvalue, out)
            return None
        op = e.op[:-1]
        z = self.expr(e.rvalue, out)
        if isinstance(self.ctypes.get(x), CPtr) and op in ("+", "-") and isinstance(self.cty(z), CInt):
            out.append(PtrArith(x, Var(x), z, op == "-" and _config().generics, line=line, text=text))      # p += n, p -= n
            return None
        if z is None or _compound_type(self.ctypes.get(x), self.cty(z), op) is None:
            self._opaque(out, e, "compound assignment the types cannot see", x)
            return None
        t = _compound_type(self.ctypes[x], self.cty(z), op)
        n = len(out)
        tmp = self.temp(t)
        out.append(Prim(tmp, op, Var(x), z, t, line=line, text=text))
        self.finish(x, Var(tmp), out, n, e, line, text)
        return None

    # -- statements
    def stmts(self, node, out: list):
        if node is None:
            return
        if isinstance(node, c_ast.Compound):
            self.scopes.append({})
            for item in node.block_items or []:
                self.stmts(item, out)
            self.scopes.pop()
        elif isinstance(node, c_ast.Decl):
            if isinstance(node.type, c_ast.FuncDecl):
                return
            try:
                t = ctype_of(node.type, self.prog.tenv)
            except CUnsupported as ex:
                t = None
                reason = str(ex)
            x = self.declare(node.name, t)
            if t is None:
                self.ctypes.pop(x, None)
                self._opaque(out, node, f"declaration of unsupported type ({reason})", x)
                return
            if node.init is not None:
                if isinstance(node.init, c_ast.InitList) and isinstance(t, CStruct):
                    self.struct_init(x, t, node.init, out, node)
                elif isinstance(node.init, c_ast.InitList) and isinstance(t, CPtr):
                    # an array initializer: element i := v
                    for i, sub in enumerate(node.init.exprs):
                        if isinstance(sub, (c_ast.InitList, c_ast.NamedInitializer)):
                            self.expr(sub, out)
                            continue
                        v = self.expr(sub, out)
                        if v is not None:
                            v = self.convert(v, t.elem, out, _line(node), c_text(sub))
                            out.append(Store(base=Var(x), step="[]", v=v, index=Lit(i, C_SIZE), init=True,
                                             line=_line(node), text=c_text(node)))
                elif isinstance(node.init, c_ast.InitList):
                    for sub in node.init.exprs:
                        self.expr(sub, out)
                    self._opaque(out, node, "initializer list", x)
                else:
                    self.store(x, node.init, out)
        elif isinstance(node, c_ast.DeclList):
            for d in node.decls:
                self.stmts(d, out)
        elif isinstance(node, c_ast.Assignment):
            self.assignment(node, out)
        elif isinstance(node, c_ast.Return):
            y = self.expr(node.expr, out) if node.expr is not None else None
            if node.expr is not None and y is None:
                tmp = self.temp(self.fn.ret)
                self._opaque(out, node, "returned value the types cannot see", tmp)
                y = Var(tmp)
            if y is not None:
                y = self.convert(y, self.fn.ret, out, _line(node), c_text(node))
            out.append(Return(y, line=_line(node), text=c_text(node)))
        elif isinstance(node, c_ast.If):
            c = self.expr(node.cond, out)
            a, b = [], []
            self.stmts(node.iftrue, a)
            self.stmts(node.iffalse, b)
            out.append(If(c, a, b, line=_line(node), text=f"if ({c_text(node.cond)})"))
        elif isinstance(node, c_ast.While):
            pre = []
            c = self.expr(node.cond, pre)
            body = []
            self.stmts(node.stmt, body)
            out += pre
            out.append(While(c, body + pre, line=_line(node), text=f"while ({c_text(node.cond)})"))
        elif isinstance(node, c_ast.DoWhile):
            body = []
            self.stmts(node.stmt, body)
            c = self.expr(node.cond, body)
            out += body
            out.append(While(c, body, line=_line(node), text=f"do ... while ({c_text(node.cond)})"))
        elif isinstance(node, c_ast.For):
            self.scopes.append({})
            self.stmts(node.init, out)
            pre = []
            c = self.expr(node.cond, pre) if node.cond is not None else Lit(1, C_INT)
            body = []
            self.stmts(node.stmt, body)
            if node.next is not None:
                self.expr(node.next, body)
            out += pre
            out.append(While(c, body + pre, line=_line(node), text=f"for (...; {c_text(node.cond) if node.cond else ''}; ...)"))
            self.scopes.pop()
        elif isinstance(node, c_ast.Switch):
            c = self.expr(node.cond, out)
            body = []
            self.stmts(node.stmt, body)
            out.append(If(c, body, [], line=_line(node), text=f"switch ({c_text(node.cond)})"))
        elif isinstance(node, (c_ast.Case, c_ast.Default)):
            for s in node.stmts or []:
                self.stmts(s, out)
        elif isinstance(node, c_ast.Label):
            self.stmts(node.stmt, out)
        elif isinstance(node, (c_ast.Break, c_ast.Continue, c_ast.Goto, c_ast.EmptyStatement,
                               c_ast.Pragma)):
            pass
        elif isinstance(node, (c_ast.Typedef, c_ast.Struct, c_ast.Enum)):
            pass
        else:
            self.expr(node, out)


def struct_key(st: CStruct) -> str:
    """How a C struct is named in proposals: its tag (for an anonymous `typedef struct {...} T`,
    the frontend uses the typedef name as the tag)."""
    return st.name


def _compound_type(tx, tz, op: str):
    """The C type `x op= z` computes in (C's usual arithmetic conversions; a shift in x's promoted
    type), or None where the types cannot follow it (a pointer, a struct, a shift of a float)."""
    if isinstance(tx, CInt) and isinstance(tz, CInt):
        return promote(tx) if op in ("<<", ">>") else arith_conv(tx, tz)
    if isinstance(tx, (CInt, CFloat)) and isinstance(tz, (CInt, CFloat)) and op in ("+", "-", "*", "/") \
            and _config().float_compound:
        return max((t for t in (tx, tz) if isinstance(t, CFloat)), key=lambda t: t.bits)
    return None


def _load_args(pl: dict) -> dict:
    return {k: pl[k] for k in ("base", "step", "field", "index", "ctag") if k in pl}


def _store_args(pl: dict) -> dict:
    return _load_args(pl)


def _lossy(frm: CInt, to: CInt) -> bool:
    if to.boolean:
        return not frm.boolean
    lo, hi = c_bounds(frm)
    tlo, thi = c_bounds(to)
    return lo < tlo or hi > thi


def _wrap_to(v: int, to: CInt) -> int:
    if to.boolean:
        return int(v != 0)
    b = c_bits(to)
    v &= (1 << b) - 1
    return v - (1 << b) if to.signed and v >= 1 << (b - 1) else v


def _float_const(text: str):
    t = text.lower()
    bits = 32 if t.endswith("f") else 80 if t.endswith("l") else 64
    try:
        return Lit(float.fromhex(t.rstrip("fl")) if t.startswith("0x") else float(t.rstrip("fl")), CFloat(bits))
    except ValueError:
        return None


def _float_conv(a, b):
    """C's usual arithmetic conversion when a float is involved: the widest float wins."""
    fs = [t for t in (a, b) if isinstance(t, CFloat)]
    return max(fs, key=lambda t: t.bits)


def _float_change(frm, to) -> bool:
    """A conversion between a float and another arithmetic type (or another float width): C does it
    implicitly, Rust needs `as`."""
    return (isinstance(frm, (CInt, CFloat)) and isinstance(to, (CInt, CFloat))
            and (isinstance(frm, CFloat) or isinstance(to, CFloat)) and frm != to)


def _lit_as(lit: Lit, to):
    """A constant converted to another arithmetic type (C's rules: float → int truncates)."""
    if isinstance(to, CFloat):
        return Lit(float(lit.value), to)
    return Lit(_wrap_to(int(lit.value), to), to)


def _line(node) -> int:
    return node.coord.line if getattr(node, "coord", None) else 0


def _uses(a) -> set:
    return {a.name} if isinstance(a, Var) else set()


def _reads(s) -> set:
    """The variables a (non-compound) statement reads."""
    out = set()
    for k, v in vars(s).items():
        if k in ("x", "line", "text"):
            continue
        if isinstance(v, Var):
            out.add(v.name)
        elif isinstance(v, (list, tuple)):
            out |= {a.name for a in v if isinstance(a, Var)}
        elif isinstance(v, dict):
            out |= {a.name for a in v.values() if isinstance(a, Var)}
    return out


_IDENT = re.compile(r"[A-Za-z_]\w*")
_ADDR_IN_TEXT = re.compile(r"&\s*\(?\s*([A-Za-z_]\w*)")


def dead_constant_stores(fn: LFunction) -> set:
    """ids of the statements `x := c` (c a literal or NULL) whose value no path reads: x is assigned
    again, or the function ends, before any read (`free(x); x = NULL;`, `p = NULL;` overwritten
    before use). Such a value never reaches a Rust value, so it constrains no type (condition
    `dead_stores`; off: none, every constant store constrains its slot). An opaque
    statement reads the variables its C text names (its text is the preprocessed C expression, so a
    read is spelled there; without a text it reads every variable), and an opaque assignment
    `x := <unseen value>` overwrites x (satc's `double *nw = NULL; nw = alloca(..)`); a variable whose
    address is taken, by an `&` statement or inside an opaque text (`f(&x)`), is never dead.
    Liveness is tracked only for the variables with such a store (each variable's liveness depends on
    its own reads and writes alone), so the sets stay small in a body of thousands of temporaries
    (merkle-tree-c's unrolled blake2b_compress); the result is computed once per function."""
    if not _config().dead_stores:
        return set()
    if getattr(fn, "_dead", None) is not None:
        return fn._dead
    escaped = {s.y.name for s in fn.walk() if isinstance(s, AddrOf) and isinstance(s.y, Var)}
    escaped |= {m for s in fn.walk() if isinstance(s, Opaque) and s.text
                for m in _ADDR_IN_TEXT.findall(s.text)}
    every = {s.x for s in fn.walk() if isinstance(s, Assign) and isinstance(s.y, (Lit, Null))
             and s.x not in escaped and s.x not in fn.temps}
    dead: set = set()
    if not every:
        fn._dead = dead
        return dead

    def block(body, live_out: set) -> set:
        live = set(live_out)
        for s in reversed(body):
            live = stmt(s, live)
        return live

    def stmt(s, live: set) -> set:
        if isinstance(s, If):
            return (_reads(s) & every) | block(s.then, live) | block(s.els, live)
        if isinstance(s, While):
            cur = set(live)
            rs = _reads(s) & every
            while True:
                nxt = live | rs | block(s.body, cur | rs)
                if nxt == cur:
                    return cur
                cur = nxt
        if isinstance(s, Return):
            return _reads(s) & every                 # nothing after a return runs
        if isinstance(s, Opaque):
            if not s.text:
                return every                         # it may read anything
            reads = set(_IDENT.findall(s.text)) & every
            return ((live - {s.x}) if s.x in every and s.x not in reads else live) | reads
        x = getattr(s, "x", None)
        if isinstance(s, Assign) and isinstance(s.y, (Lit, Null)) and x in every and x not in live:
            dead.add(id(s))
        return ((live - {x}) if x in every else live) | (_reads(s) & every)

    block(fn.body, set())
    fn._dead = dead
    return dead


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


def lower_function(prog: CProgram, fn: CFunction) -> LFunction:
    lw = _Lowerer(prog, fn)
    body: list = []
    lw.stmts(fn.body, body)
    lf = LFunction(fn.name, list(fn.params), fn.ret, body, lw.ctypes, lw.temps, set(),
                   lw.external, lw.opaque, texts=lw.texts)
    lf.relevant = relevant_vars(lf)
    return lf


class Lowered(dict):
    """name -> LFunction, plus the program's C structs by the names proposals use for them
    (`structs`: tag or typedef -> CStruct)."""
    structs: dict = {}
    consts: dict = {}


def lower_program(prog: CProgram, names: list | None = None) -> dict:
    """Every defined function, then every function that is only declared (its prototype, e.g. in a
    header, gives its C signature; it has no body to generate constraints from)."""
    out = Lowered()
    out.structs = dict(prog.structs)
    out.consts = {**{k: v for k, v in prog.consts.items()}, **dict(prog.enums)}   # for relations
    for k, v in prog.tenv.items():
        if isinstance(v, CStruct) and not k.startswith("struct "):
            out.structs.setdefault(k, v)
    for n in names or list(prog.functions) + [p for p in prog.prototypes if p not in prog.functions]:
        if n in prog.functions:
            out[n] = lower_function(prog, prog.functions[n])
        elif n in prog.prototypes:
            d = prog.prototypes[n]
            params = [(p or f"arg{i}", t) for i, (p, t) in enumerate(d.params, 1)]   # `int f(int, char *)`
            out[n] = LFunction(n, params, d.ret, [], dict(params), set(), set(), has_body=False)
    return out

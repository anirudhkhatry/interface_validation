"""Data flows between calls inside one caller, by reaching definitions over access paths.

A *flow* links a producer call to a later consumer call in the same caller (a library function
or a client) when a value the producer made reaches one of the consumer's arguments. Both
`project.edges` (checks A5, C, D) and `conversions.flows` (check E) are derived from here.

Locations are access paths into the caller's state:

    x            a local or parameter            x.f.g        a field of it
    *p           what pointer variable p points to (p = &x makes *p the path x)
    *p.f         p->f, (*p).f                    x.[]         any element of array x

Writers. Walking the caller in evaluation order, each location holds the set of its possible
last writers:
    ("ret", path)        the return value of call i, stored at the location (x = f(..), x.f = f(..),
                         p->f = f(..)), path = the part of that value now at the location
    ("out", q, path)     call i wrote the location through its non-const pointer parameter q
                         (f(&x), f(p) with p pointing to it, f(buf) for an array buffer)
    plain                anything else: assignments not from a call, ++/--, unknown functions
                         given the location's address. A plain write ends every flow through it.
Copies (y = x, y = x.f) carry the writers along. A write to a location replaces the writers of
it and of everything below it (the *last* writer wins: in init(&s); push(&s); pop(&s) the
flows are init -> push and push -> pop, not init -> pop). `if` / `switch` branches start from
the same state and are merged (union of writers); a loop body is walked twice (values reach the
next iteration) and merged with the state before the loop (it may not run).

Bindings. For a consumer argument, the binding says how its C value is obtained from one
producer call (the vocabulary of `conversions.consumer_inputs`):
    ("ret",)               the producer's return value
    ("ret_field", path)    a field of it (Bytes b = make(..); use(b.len))
    ("ret_ref",)           a pointer to a local holding it (Bytes b = make(..); use(&b))
    ("arg", q)             a pointer to the object the producer wrote through q (make(&b); use(&b)),
                           or a variable passed to both calls and unchanged in between (the same
                           scalar, or the same buffer, which the producer only read)
    ("deref", q, path)     the object (or a field of it) the producer wrote through q, by value
                           (make(&b); use(b), use(b.len))
    ("const", k), ("op", o, b1, b2)   small expressions over the above
A location written by a call and then partly overwritten (make(&b); b.len = 0; use(b)) has no
single producer and yields no flow. Values through the heap (pointer fields followed across
calls, containers) and through other functions' state are not tracked.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from pycparser import c_ast

from .types import CPtr, CVoid

PLAIN = (-1, ("plain",))


@dataclass
class Flow:
    """A consumer call in `caller` linked to an earlier producer call (C level)."""
    producer: str
    consumer: str
    caller: str
    line: int
    binding: dict              # consumer C param -> bind (see the module docstring)


@dataclass
class _Call:
    idx: int
    name: str
    args: list
    line: int
    reads: dict = field(default_factory=dict)   # arg index -> {producer idx: bind}
    scalar_state: dict = field(default_factory=dict)   # ID arg name -> writers of it at the call
    id_reads: dict = field(default_factory=dict)       # ID inside an argument -> {producer idx: bind}


def _const(e):
    if isinstance(e, c_ast.Constant) and e.type == "int":
        try:
            return int(e.value.rstrip("uUlL"), 0)
        except ValueError:
            return None
    return None


class _Walker:
    def __init__(self, prog, fname, known):
        self.prog, self.fname, self.known = prog, fname, known
        self.calls: list = []
        self.by_node: dict = {}     # id(FuncCall) -> _Call
        self.arrays: set = set()    # local array variables (decay to their own address)
        self.ptrs: set = {n for n, t in prog[fname].params if isinstance(t, CPtr)}
        self.alias: dict = {}       # pointer local -> path it points to (p = &x)

    # ------------------------------------------------------------ paths
    def path(self, e):
        if isinstance(e, c_ast.ID):
            return (e.name,)
        if isinstance(e, c_ast.StructRef):
            base = self.path(e.name) if e.type == "." else self.deref(e.name)
            return None if base is None else base + (e.field.name,)
        if isinstance(e, c_ast.UnaryOp) and e.op == "*":
            return self.deref(e.expr)
        if isinstance(e, c_ast.ArrayRef):
            base = self.pointee(e.name)
            return None if base is None else base + ("[]",)
        if isinstance(e, c_ast.Cast):
            return self.path(e.expr)
        return None

    def deref(self, e):
        if isinstance(e, c_ast.ID):
            return self.alias.get(e.name, ("*" + e.name,))
        return None

    def pointee(self, e):
        """The location a pointer-valued expression points to (whole object), or None."""
        if isinstance(e, c_ast.UnaryOp) and e.op == "&":
            return self.path(e.expr)
        if isinstance(e, c_ast.Cast):
            return self.pointee(e.expr)
        if isinstance(e, c_ast.ID):
            if e.name in self.arrays:
                return (e.name,)
            return self.deref(e)
        if isinstance(e, c_ast.StructRef):      # an array field decays to its address
            return self.path(e)
        return None

    # ------------------------------------------------------------ state
    @staticmethod
    def _below(a, b):
        return len(b) > len(a) and b[:len(a)] == a

    def write(self, st, loc, writers):
        for k in [k for k in st if k == loc or self._below(loc, k)]:
            del st[k]
        st[loc] = frozenset(writers)

    def lookup(self, st, loc):
        """[(producer idx, how)] for the value at `loc`, or None (no single source / input)."""
        if any(self._below(loc, k) for k in st):
            return None                       # partly overwritten after the last whole write
        for n in range(len(loc), 0, -1):
            pre = loc[:n]
            if pre in st:
                rest = loc[n:]
                out = []
                for i, how in st[pre]:
                    if how[0] == "plain":
                        return None
                    out.append((i, (how[0],) + tuple(how[1:-1]) + (how[-1] + rest,)))
                return out
        return []                              # never written in this caller: an input

    @staticmethod
    def merge(a, b):
        out = dict(a)
        for k, v in b.items():
            out[k] = out.get(k, frozenset()) | v
        for k in a:
            if k not in b:
                out[k] = out[k]
        return out

    # ------------------------------------------------------------ statements
    def stmt(self, s, st):
        if s is None:
            return st
        if isinstance(s, c_ast.Compound):
            for x in s.block_items or []:
                st = self.stmt(x, st)
            return st
        if isinstance(s, c_ast.If):
            st = self.expr(s.cond, st)
            return self.merge(self.stmt(s.iftrue, dict(st)), self.stmt(s.iffalse, dict(st)))
        if isinstance(s, (c_ast.For, c_ast.While, c_ast.DoWhile)):
            if isinstance(s, c_ast.For) and s.init is not None:
                st = self.stmt(s.init, st) if isinstance(s.init, c_ast.DeclList) else self.expr(s.init, st)
            before = dict(st)
            for _ in range(2):
                inner = self.expr(s.cond, dict(st)) if s.cond is not None else dict(st)
                inner = self.stmt(s.stmt, inner)
                if isinstance(s, c_ast.For) and s.next is not None:
                    inner = self.expr(s.next, inner)
                st = self.merge(before, inner)
            return st
        if isinstance(s, c_ast.Switch):
            st = self.expr(s.cond, st)
            return self.merge(st, self.stmt(s.stmt, dict(st)))
        if isinstance(s, (c_ast.Case, c_ast.Default)):
            for x in s.stmts or []:
                st = self.stmt(x, st)
            return st
        if isinstance(s, c_ast.DeclList):
            for d in s.decls:
                st = self.stmt(d, st)
            return st
        if isinstance(s, c_ast.Decl):
            if isinstance(s.type, c_ast.ArrayDecl):
                self.arrays.add(s.name)
            if isinstance(s.type, c_ast.PtrDecl):
                self.ptrs.add(s.name)
            if s.init is not None and not isinstance(s.init, c_ast.InitList):
                st = self.expr(s.init, st)
                self.assign((s.name,), s.init, st)
            elif s.init is not None:
                self.write(st, (s.name,), [PLAIN])
            return st
        if isinstance(s, c_ast.Return):
            return self.expr(s.expr, st) if s.expr is not None else st
        if isinstance(s, c_ast.Label):
            return self.stmt(s.stmt, st)
        if isinstance(s, c_ast.Node):
            return self.expr(s, st)
        return st

    def assign(self, loc, rhs, st):
        while isinstance(rhs, c_ast.Cast):
            rhs = rhs.expr
        if loc is None:
            return
        if isinstance(rhs, c_ast.FuncCall) and id(rhs) in self.by_node:
            self.write(st, loc, [(self.by_node[id(rhs)].idx, ("ret", ()))])
            return
        if len(loc) == 1 and loc[0] in self.ptrs and isinstance(rhs, c_ast.UnaryOp) and rhs.op == "&":
            target = self.path(rhs.expr)
            if target is not None:
                self.alias[loc[0]] = target
        src = self.path(rhs)
        if src is not None:
            found = self.lookup(st, src)
            if found:
                self.write(st, loc, found)
                return
        self.write(st, loc, [PLAIN])

    # ------------------------------------------------------------ expressions
    def expr(self, e, st):
        if e is None:
            return st
        if isinstance(e, c_ast.FuncCall):
            for a in (e.args.exprs if e.args else []):
                st = self.expr(a, st)
            self.call(e, st)
            return st
        if isinstance(e, c_ast.Assignment):
            st = self.expr(e.rvalue, st)
            loc = self.path(e.lvalue)
            if e.op == "=":
                self.assign(loc, e.rvalue, st)
            elif loc is not None:
                self.write(st, loc, [PLAIN])
            return st
        if isinstance(e, c_ast.UnaryOp) and e.op in ("++", "--", "p++", "p--"):
            loc = self.path(e.expr)
            if loc is not None:
                self.write(st, loc, [PLAIN])
            return st
        for _, c in e.children():
            st = self.expr(c, st)
        return st

    def call(self, node, st):
        name = node.name.name if isinstance(node.name, c_ast.ID) else None
        args = list(node.args.exprs) if node.args else []
        if name not in self.known:
            for a in args:     # an unknown function given an address may write there
                loc = self.pointee(a) if not (isinstance(a, c_ast.ID) and a.name not in self.ptrs
                                              and a.name not in self.arrays) else None
                if loc is not None:
                    self.write(st, loc, [PLAIN])
            return
        if id(node) in self.by_node:           # second walk of a loop body
            c = self.by_node[id(node)]
        else:
            c = _Call(len(self.calls), name, args, node.coord.line if node.coord else 0)
            self.calls.append(c)
            self.by_node[id(node)] = c
        params = self.prog[name].params
        for k, a in enumerate(args):
            if k >= len(params):
                break
            t = params[k][1]
            got = self._reads(a, t, st)
            for i, b in got.items():
                c.reads.setdefault(k, {}).setdefault(i, set()).add(b)
            for sub in _ids(a):              # for small expressions over produced values (k + 1)
                if sub.name not in c.id_reads:
                    c.id_reads[sub.name] = {i: b for i, b in self._reads(sub, None, st).items() if b == ("ret",)}
            if isinstance(a, c_ast.ID):     # writers of the variable and of what it points to
                loc = self.pointee(a) if isinstance(t, CPtr) else None
                c.scalar_state[a.name] = (st.get((a.name,)), st.get(loc) if loc is not None else None)
        for k, a in enumerate(args):            # then the call's own writes
            if k >= len(params):
                break
            t = params[k][1]
            if isinstance(t, CPtr) and not t.const and not isinstance(t.elem, CVoid):
                loc = self.pointee(a)
                if loc is not None:
                    self.write(st, loc, [(c.idx, ("out", params[k][0], ()))])

    def _reads(self, a, t, st) -> dict:
        """{producer idx: bind} for one consumer argument."""
        while isinstance(a, c_ast.Cast):
            a = a.expr
        if isinstance(a, c_ast.FuncCall) and id(a) in self.by_node:
            return {self.by_node[id(a)].idx: ("ret",)}
        out = {}
        if isinstance(t, CPtr):
            loc = self.pointee(a)
            for i, how in (self.lookup(st, loc) or []) if loc is not None else []:
                if how[0] == "out" and how[2] == ():
                    out[i] = ("arg", how[1])
                elif how[0] == "ret" and how[1] == ():
                    out[i] = ("ret_ref",)
            return out
        loc = self.path(a)
        for i, how in (self.lookup(st, loc) or []) if loc is not None else []:
            if how[0] == "ret":
                out[i] = ("ret",) if how[1] == () else ("ret_field", how[1])
            else:
                out[i] = ("deref", how[1], how[2])
        return out


def _expr_bind(e, producer: _Call, consumer: _Call, w: _Walker):
    """Bindings of an argument that carry no output: an unchanged scalar passed to both calls,
    constants, and small arithmetic over them (as in the former syntactic analysis)."""
    while isinstance(e, c_ast.Cast):
        e = e.expr
    k = _const(e)
    if k is not None:
        return ("const", k)
    if isinstance(e, c_ast.BinaryOp) and e.op in ("+", "-", "*"):
        l, r = _expr_bind(e.left, producer, consumer, w), _expr_bind(e.right, producer, consumer, w)
        return None if l is None or r is None else ("op", e.op, l, r)
    if isinstance(e, c_ast.ID):
        if consumer.id_reads.get(e.name, {}).get(producer.idx) == ("ret",):
            return ("ret",)
        pparams = w.prog[producer.name].params
        for j, pa in enumerate(producer.args):
            if isinstance(pa, c_ast.ID) and pa.name == e.name and j < len(pparams) \
                    and e.name in producer.scalar_state \
                    and producer.scalar_state[e.name] == consumer.scalar_state.get(e.name):
                return ("arg", pparams[j][0])    # unchanged between the calls: the same value / buffer
    return None


def _ids(e):
    if isinstance(e, c_ast.ID):
        yield e
    elif isinstance(e, (c_ast.BinaryOp, c_ast.Cast, c_ast.UnaryOp)):
        for _, c in e.children():
            yield from _ids(c)


def analyze(prog, caller: str, known: set) -> list[Flow]:
    """Every flow (producer call -> consumer call) inside `caller`."""
    w = _Walker(prog, caller, known)
    w.stmt(prog[caller].body, {})
    out, seen = [], set()
    for c in w.calls:
        cparams = prog[c.name].params
        producers = sorted({i for per in c.reads.values() for i in per} |
                           {i for per in c.id_reads.values() for i in per})
        for i in producers:
            if i == c.idx:
                continue
            p = w.calls[i]
            binding = {}
            for k, a in enumerate(c.args):
                if k >= len(cparams):
                    break
                q = cparams[k][0]
                binds = c.reads.get(k, {}).get(i)
                if binds and len(binds) == 1:
                    binding[q] = next(iter(binds))
                else:
                    b = _expr_bind(a, p, c, w)
                    if b is not None:
                        binding[q] = b
            key = (p.name, c.name, c.line, repr(sorted(binding.items(), key=repr)))
            if key not in seen:
                seen.add(key)
                out.append(Flow(p.name, c.name, caller, c.line, binding))
    return out


def all_flows(prog, known: set) -> list[Flow]:
    out = []
    for caller in prog.functions:
        out += analyze(prog, caller, known)
    return out

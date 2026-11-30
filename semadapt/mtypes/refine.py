"""The refinement layer of the migration-type checker (docs/mtypes_notes/design-refinements.md,
docs/mtypes_notes/10-refinements.md): representation relations ψ(c, r) between C values and Rust
values, given by the proposal, verified by per-statement verification conditions discharged by z3.

Entry point: `check_relations(funcs, doc, prog_structs=None, consts=None) -> RefineResult`
(`funcs`: `lower_source(load(dir))`; `consts`: enum constants and macros, e.g. `parse_c(..).enums`).
`check_project(path, doc)` does the loading.

Where relations are written in the proposal (backward compatible with today's format):

    "functions": {"f": {"params": {"x": {"type": "Option<NodeRef>", "relation": "..."},
                                   "(data, length, capacity)": {"type": "&mut Vec<u8>",
                                        "relation": "len(v') == *length && cap(v') == *capacity",
                                        "name": "v", "invariant": "*length <= *capacity"}},
                        "ret": {"type": "Result<(), ()>", "relation": "is_ok(ret') <=> ret == 0"},
                        "locals": {"y": {"type": ..., "relation": ...}}}},
    "structs": {"node_t": {"rust": "Node", "fields": {"left": "Option<NodeRef>", ...},
                           "relations": {"left": "(none(left') <=> left == t.nil) && ..."},
                           "invariant": "left != NULL", "context": {"t": "rbtree"}}},
    "enums": {"Color": {"Red": 0, "Black": 1}}          (or a list of variant names)

In a slot relation, `x` is the C value and `x'` the Rust value (`ret` / `ret'` for the result); other
C parameters and locals of the function may be mentioned (`x == t->nil`). In a struct relation the
field names are the C fields of the same object, `f'` the Rust field, `self` the object's address;
any other name (`t` in `t.nil`) is a *context*: a pointer to another struct (`"context"`, or inferred
from the fields used), bound in each function to its variable of that name and type, else to its only
variable of that type, else to an unknown pointer. A group `"(a, b, c)"` in "params" relates several C
parameters to one Rust value, written `<name>'` (`"name"`, default: any single primed name).

`<=>` binds loosest, then `=>`, `||`, `&&`, `!` (write `(none(x') <=> x == NULL) && ...`).
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from pathlib import Path

import z3

from ..cfront import arith_conv
from ..types import C_INT, CInt, CPtr, CStruct, CVoid
from .core import c_bounds, c_convert, default_rust, group_members, rust_struct_name
from .lower import (AddrOf, Assign, Call, Cast, Free, If, Lit, Load, Null, Opaque, Prim, PtrArith,
                    Return, Store, Str, TableRead, Var, While, dead_constant_stores)
from . import refine_logic as RL
from .config import current as _config
from .refine_logic import NULL, PADD, PBASE, POFF, PTR, RDesc, RefineError, padd_facts

LIMITATIONS = [
    "Path facts: a VC knows the enclosing if/while conditions, the preconditions (\"requires\"), and "
    "what the preceding statements of the same straight-line block established (x == e after "
    "x = e, p->f == v after p->f = v, !c after `if (c) return ..;` in the same block), each dropped "
    "once a variable it reads is reassigned, the memory it reads is written, or a call happens. "
    "Still missing: joins (nothing known after an if/else from either branch), facts across loop "
    "iterations (no loop invariants; a while's exit condition is not a fact), early returns in an "
    "enclosing or other block, and facts from inside a nested block. A relation that is only valid "
    "thanks to such a fact is reported as a conflict (false alarm); nothing is accepted because of one.",
    "Array bounds are not checked: with len(a') == n, an access a[i] gets no VC i < len(a'); Rust's "
    "run-time bounds checks and the later tests cover them. Element invariants (\"elements\") are "
    "assumed for each element read and checked for each element stored, not for elements a callee "
    "or a memcpy writes.",
    "Calls invalidate every fact about memory (the callee may write what its arguments reach; "
    "there are no postconditions): `vec_splice_(..); v->length -= count;` no longer knows the "
    "precondition count <= v->length.",
    "Struct invariants (and group invariants) are assumed, at function entry and after calls to "
    "project functions, never checked; a store that breaks one is not reported. They are used to "
    "check totality (VC1: every state they allow has a Rust value).",
    "Every VC is local to one statement: a relation that is consistent but means something else "
    "(Red and Black swapped, a different but used-consistently sentinel; len and capacity swapped "
    "unless an invariant makes the swap non-total) is not detected.",
]

_TIMEOUT_MS = 10000


# ------------------------------------------------------------------ results


@dataclass
class Conflict:
    label: str             # V1, V2, ...
    vc: str                # VC1 ... VC5
    function: str
    line: int
    text: str              # the C it came from
    relations: list        # [(label, owner, relation text)]
    message: str           # plain English
    counterexample: dict   # {"C": {...}} or {"state 1": {...}, "state 2": {...}, "Rust": {...}}
    loc: str = ""          # file:line in the original sources (when the Source is known)

    def __str__(self):
        rel = ", ".join(f"{l} ({o})" for l, o, _ in self.relations)
        where = (f"{self.function} ({self.loc})" if self.loc else f"{self.function}:{self.line}") \
            if self.function else "proposal"
        return f"{self.label} [{self.vc}] {where} `{self.text}` — {self.message}  [relations: {rel}]"


@dataclass
class RefineResult:
    ok: bool
    conflicts: list
    notes: list
    unsupported: list
    relations: list                                   # [(label, owner, text)]
    stats: dict = field(default_factory=dict)         # VC kind -> {"checked", "failed", "unknown"}
    limitations: list = field(default_factory=lambda: list(LIMITATIONS))

    def text(self) -> str:
        out = [f"refinement relations: {len(self.relations)}, conflicts: {len(self.conflicts)}, "
               f"unsupported: {len(self.unsupported)}"]
        for l, o, t in self.relations:
            out.append(f"  {l}: {o}: {t}")
        for c in self.conflicts:
            out.append(str(c))
            for k, v in c.counterexample.items():
                out.append(f"    {k}: {v}")
        for n in self.notes:
            out.append(f"note: {n}")
        for u in self.unsupported:
            out.append(f"unsupported: {u}")
        for l in self.limitations:
            out.append(f"limitation: {l}")
        return "\n".join(out)

    def to_json(self) -> dict:
        return {"ok": self.ok, "relations": [list(r) for r in self.relations],
                "conflicts": [{"label": c.label, "vc": c.vc, "function": c.function, "line": c.line,
                               "loc": c.loc, "text": c.text, "relations": [list(r) for r in c.relations],
                               "message": c.message, "counterexample": c.counterexample}
                              for c in self.conflicts],
                "notes": self.notes, "unsupported": self.unsupported, "stats": self.stats,
                "limitations": self.limitations}


# ------------------------------------------------------------------ the proposal's relations


@dataclass
class Relation:
    label: str
    owner: str             # "field left of struct node_t", "parameter x of f", ...
    text: str
    ast: object
    kind: str              # slot | group | field | invariant

    @property
    def ref(self):
        return (self.label, self.owner, self.text)


@dataclass(eq=False)
class Group:
    func: str
    members: tuple
    rname: str             # the Rust name (without prime)
    rtype: str
    desc: RDesc
    rel: Relation
    inv: Relation | None = None


class Spec:
    """The relations, types and invariants of one proposal."""

    def __init__(self, funcs: dict, doc: dict, structs: dict, consts: dict):
        self.funcs, self.doc = funcs, doc
        self.structs = structs                    # tag/typedef -> CStruct
        self.consts = dict(consts)
        self.relations: list = []
        self.unsupported: list = []
        self.notes: list = []
        self.enums = {}
        for name, v in (doc.get("enums") or {}).items():
            if isinstance(v, dict):
                self.enums[name] = tuple((k, d) for k, d in v.items())
            else:
                self.enums[name] = tuple((k, None) for k in v)
        self.rust_struct: dict = {}               # C tag -> Rust struct name
        self.tag_of_rust: dict = {}
        self.field_types: dict = {}               # (tag, field) -> Rust type text
        self.field_rel: dict = {}                 # (tag, field) -> Relation
        self.struct_inv: dict = {}                # tag -> Relation
        self.context: dict = {}                   # tag -> {name: tag}
        self.elem_inv: dict = {}                  # ("field", tag, f) / ("slot", f, n) / ("group", f, members) -> Relation
        self.requires: dict = {}                  # f -> [Relation]
        sdoc = doc.get("structs") or {}
        for key, entry in sdoc.items():
            st = structs.get(key)
            if not isinstance(st, CStruct):
                continue                          # the type layer reports it
            tag = st.name
            rust = rust_struct_name(entry.get("rust", key))
            self.rust_struct[tag] = rust
            self.tag_of_rust[rust] = tag
        self.sorts = RL.RustSorts(self.enums, set(self.tag_of_rust))
        for key, entry in sdoc.items():
            st = structs.get(key)
            if not isinstance(st, CStruct):
                continue
            tag = st.name
            rels = dict(entry.get("relations") or {})
            elems = dict(entry.get("elements") or {})
            for f, v in (entry.get("fields") or {}).items():
                if isinstance(v, dict):
                    self.field_types[(tag, f)] = v.get("type", "")
                    if v.get("relation"):
                        rels.setdefault(f, v["relation"])
                    if v.get("elements"):
                        elems.setdefault(f, v["elements"])
                else:
                    self.field_types[(tag, f)] = v
            for f, text in elems.items():
                r = self._rel(f"elements of field {f} of struct {key}", text, "elements")
                if r is not None:
                    self.elem_inv[("field", tag, f)] = r
            self.context[tag] = dict(entry.get("context") or {})
            for f, text in rels.items():
                r = self._rel(f"field {f} of struct {key}", text, "field")
                if r is not None:
                    self.field_rel[(tag, f)] = r
            # the struct invariant, and invariants written in a field's entry (they are about the
            # object's fields as well: `"idxptr": {.., "invariant": "idxptr - idxpool >= 0"}`)
            invs = [entry["invariant"]] if entry.get("invariant") else []
            invs += [v["invariant"] for v in (entry.get("fields") or {}).values()
                     if isinstance(v, dict) and isinstance(v.get("invariant"), str) and v["invariant"].strip()
                     and _config().array_pointers]
            if invs:
                text = invs[0] if len(invs) == 1 else " && ".join(f"({x})" for x in invs)
                r = self._rel(f"invariant of struct {key}", text, "invariant")
                if r is not None:
                    self.struct_inv[tag] = r
        # functions
        self.slot_types: dict = {}                # (f, name or "ret") -> Rust type text
        self.slot_rel: dict = {}                  # (f, name) -> Relation
        self.groups: dict = {}                    # f -> [Group]
        self.member: dict = {}                    # (f, C param) -> Group
        self.order: dict = {}                     # f -> [param names]
        for f, entry in (doc.get("functions") or {}).items():
            lf = funcs.get(f)
            if lf is None:
                continue
            self.order[f] = [n for n, _ in lf.params]
            reqs = entry.get("requires") or []
            for i, text in enumerate([reqs] if isinstance(reqs, str) else reqs):
                r = self._rel(f"precondition {i + 1} of {f}", text, "requires")
                if r is not None:
                    self.requires.setdefault(f, []).append(r)
            for n, v in (entry.get("params") or {}).items():
                if group_members(n) is not None:
                    self._group(f, n, v)
                else:
                    self._slot(f, n, v, "parameter")
            if "ret" in entry:
                self._slot(f, "ret", entry["ret"], "result")
            for n, v in (entry.get("locals") or {}).items():
                self._slot(f, n, v, "local")

    def _rel(self, owner: str, text: str, kind: str) -> Relation | None:
        try:
            ast = RL.parse(text)
        except RefineError as e:
            self.unsupported.append(f"{owner}: {e}")
            return None
        r = Relation(f"R{len(self.relations) + 1}", owner, text, ast, kind)
        self.relations.append(r)
        return r

    def _slot(self, f, n, v, what):
        if isinstance(v, dict) and "len_of" in v:
            self.slot_types[(f, n)] = "usize"
            return
        if isinstance(v, dict):
            self.slot_types[(f, n)] = v.get("type", "")
            if v.get("elements"):
                r = self._rel(f"elements of {what} {n} of {f}", v["elements"], "elements")
                if r is not None:
                    self.elem_inv[("slot", f, n)] = r
            if v.get("relation"):
                r = self._rel(f"{what} {n} of {f}" if n != "ret" else f"result of {f}", v["relation"], "slot")
                if r is not None:
                    self.slot_rel[(f, n)] = r
        elif isinstance(v, str):
            self.slot_types[(f, n)] = v

    def _group(self, f, key, v):
        members = group_members(key)
        lf = self.funcs[f]
        pnames = [p for p, _ in lf.params]
        bad = [m for m in members if m not in pnames]
        if bad or not isinstance(v, dict) or "type" not in v or "relation" not in v:
            self.unsupported.append(f"{f}: group {key}: needs C parameters of {f} and "
                                    f"{{\"type\", \"relation\"}} (unknown: {', '.join(bad) or '-'})")
            return
        try:
            desc = self.sorts.of(v["type"])
        except RefineError as e:
            self.unsupported.append(f"{f}: group {key}: {e}")
            return
        rel = self._rel(f"group {key} of {f}", v["relation"], "group")
        if rel is None:
            return
        primed = RL.primed_names(rel.ast)
        rname = v.get("name") or (next(iter(primed)) if len(primed) == 1 else members[0])
        inv = self._rel(f"invariant of group {key} of {f}", v["invariant"], "invariant") if v.get("invariant") else None
        g = Group(f, members, rname, v["type"], desc, rel, inv)
        if v.get("elements"):
            r = self._rel(f"elements of group {key} of {f}", v["elements"], "elements")
            if r is not None:
                self.elem_inv[("group", f, members)] = r
        self.groups.setdefault(f, []).append(g)
        for m in members:
            self.member[(f, m)] = g

    def struct(self, tag: str) -> CStruct | None:
        st = self.structs.get(tag)
        return st if isinstance(st, CStruct) else None

    def desc(self, text: str) -> RDesc:
        return self.sorts.of(text)


# ------------------------------------------------------------------ C terms
#
# ("var", name) ("int", v) ("null",) ("field", base, f, tag) ("deref", base) ("index", base, i)
# ("addr", place) ("op", op, a, b|None, ctype) ("cast", a, ctype) ("ptradd", base, off)
# ("call", id) ("opaque", id) ("ctx", name, tag) ("ghost", id, ctype)


def deref(b):
    return b[1] if b[0] == "addr" else ("deref", b)


def subterms(t):
    yield t
    for x in t[1:]:
        if isinstance(x, tuple) and x and isinstance(x[0], str):
            yield from subterms(x)


_CMP_OPS = {"<", "<=", ">", ">=", "==", "!="}


def text_of(t) -> str:
    k = t[0]
    if k == "var":
        return "the result" if t[1] == "<ret>" else t[1]
    if k == "int":
        return str(t[1])
    if k == "null":
        return "NULL"
    if k == "field":
        b = t[1]
        if b[0] == "addr":
            return f"{text_of(b[1])}.{t[2]}"
        return f"{text_of(b)}->{t[2]}"
    if k == "deref":
        return f"*{text_of(t[1])}" if t[1][0] in ("var", "field") else f"*({text_of(t[1])})"
    if k == "index":
        return f"{text_of(t[1])}[{text_of(t[2])}]"
    if k == "addr":
        return f"&{text_of(t[1])}"
    if k == "op":
        if t[3] is None:
            return f"{t[1]}{text_of(t[2])}"
        return f"({text_of(t[2])} {t[1]} {text_of(t[3])})"
    if k == "cast":
        return f"({t[2]}) {text_of(t[1])}"
    if k == "ptradd":
        return f"({text_of(t[1])} + {text_of(t[2])})"
    if k == "call":
        return t[1].split("@")[0] + "(..)"
    if k in ("ctx", "ghost"):
        return t[1]
    return "<unknown>"


class Unsup(Exception):
    pass


def csort(ct) -> str:
    if isinstance(ct, CPtr):
        return "ptr"
    if isinstance(ct, CInt):
        return "int"
    raise Unsup(f"C type {ct} is not modelled")


# ------------------------------------------------------------------ instances


@dataclass
class Inst:
    """One relation instance: the relation (or identity) between C terms and one Rust value."""
    key: tuple
    kind: str                  # slot | group | field | deref | call | inv
    rel: Relation | None       # None: identity
    desc: RDesc | None
    cbind: dict                # C name -> term
    rust: object               # enc -> z3 (the Rust value); None for invariants
    rnames: dict               # other Rust names -> enc -> (z3, RDesc)
    term: tuple | None = None  # identity: the C term related
    own_name: str = ""         # the primed name of the own Rust value
    owner: str = ""

    @property
    def explicit(self) -> bool:
        return self.rel is not None and self.kind != "inv"


class _Env(RL.Env):
    def __init__(self, fc, enc, inst: Inst, rv):
        self.fc, self.enc, self.inst, self.rv = fc, enc, inst, rv

    def c_node(self, node):
        t = self.fc.path_term(node, self.inst.cbind)
        return self.enc.t(t), csort(self.fc.ctype(t))

    def c_addr(self, node):
        """`&place` in a relation: the place's address, encoded as the C code's `&place` is."""
        t = self.fc.path_term(node, self.inst.cbind)
        if t[0] == "deref":
            return self.enc.t(t[1])
        return self.enc.t(("addr", t))

    def rust_name(self, name):
        if name == self.inst.own_name and self.inst.rust is not None:
            return self.rv, self.inst.desc
        if name in self.inst.rnames:
            return self.inst.rnames[name](self.enc)
        if self.inst.kind == "group" and self.inst.rust is not None and not self.inst.rnames.get(name):
            return self.rv, self.inst.desc
        raise RefineError(f"unknown Rust name {name}' (known: "
                          f"{', '.join(sorted([self.inst.own_name] + list(self.inst.rnames)))})")

    def rust_field(self, x, d, name):
        tag = self.fc.spec.tag_of_rust.get(d.struct) if d.kind == "ptr" else None
        if tag is None or (tag, name) not in self.fc.spec.field_types:
            raise RefineError(f"{d.text}.{name}: not a field of a migrated struct")
        fd = self.fc.spec.desc(self.fc.spec.field_types[(tag, name)])
        return self.enc.rfield(tag, name, fd)(x), fd

    def const(self, name):
        if name in self.inst.cbind:
            return None
        if name in self.fc.spec.consts:
            v = self.fc.spec.consts[name]
            return v[0] if isinstance(v, tuple) else v
        return RL.BUILTIN_CONSTS.get(name)

    def enum_variant(self, enum, variant):
        if enum not in self.fc.spec.enums:
            raise RefineError(f"unknown enum {enum} (declare it under \"enums\")")
        d = self.fc.spec.desc(enum)
        names = [v for v, _ in d.variants]
        if variant not in names:
            raise RefineError(f"{enum} has no variant {variant}")
        return d.ctor(names.index(variant))(), d


class Enc:
    """The z3 encoding of C terms in one copy `k` of the C state (Rust values are shared between
    copies with the same `rw`). `update`: the post-state of a write."""

    def __init__(self, fc, k: int, rw: str = "", update=None, side=None, pre=None):
        self.fc, self.k, self.rw, self.update = fc, k, rw, update
        self.side = side if side is not None else []
        self.pre = pre
        self.memo: dict = {}

    def post(self, update):
        return Enc(self.fc, self.k, self.rw, update, self.side, self)

    def rconst(self, name, d: RDesc):
        return z3.Const(f"{name}'{self.rw}", d.sort)

    def rfield(self, tag, f, d: RDesc):
        return z3.Function(f"{tag}.{f}'{self.rw}", PTR, d.sort)

    def _sym(self, name, sort):
        return z3.Const(f"{name}@{self.k}", sort)

    def t(self, term):
        if term in self.memo:
            return self.memo[term]
        e = self._t(term)
        self.memo[term] = e
        return e

    def _bound(self, e, ct):
        b = c_bounds(ct) if isinstance(ct, CInt) else None
        if b is not None:
            self.side.append(z3.And(b[0] <= e, e <= b[1]))
        return e

    def _sort(self, ct):
        return PTR if csort(ct) == "ptr" else z3.IntSort()

    def _t(self, term):
        k = term[0]
        fc = self.fc
        up = self.update
        if k == "int":
            return z3.IntVal(term[1])
        if k == "null":
            return NULL
        if k == "var":
            if up is not None and up[0] == "var" and up[1] == term[1]:
                return up[2]
            ct = fc.ctype(term)
            return self._bound(self._sym(term[1], self._sort(ct)), ct)
        if k == "field":
            ct = fc.ctype(term)
            fn = z3.Function(f"{term[3]}.{term[2]}@{self.k}", PTR, self._sort(ct))
            b = self.t(term[1])
            if term[1][0] == "addr" and term[1][1][0] == "var" and fc.ctype(term[1][1]) is not None \
                    and isinstance(fc.ctype(term[1][1]), CStruct):
                b = z3.Const(f"&{term[1][1][1]}@{self.k}", PTR)
            v = self._bound(fn(b), ct)
            if up is not None and up[0] == "field" and up[1] == (term[3], term[2]):
                return z3.If(b == up[2], up[3], v)
            return v
        if k in ("deref", "index"):
            ct = fc.ctype(term)
            s = csort(ct)
            b = self.t(term[1])
            if k == "deref":
                v = self._bound(z3.Function(f"*{s}@{self.k}", PTR, self._sort(ct))(b), ct)
                if up is not None and up[0] == "deref" and up[1] == s:
                    return z3.If(b == up[2], up[3], v)
                return v
            i = self.int(term[2])
            return self._bound(z3.Function(f"[]{s}@{self.k}", PTR, z3.IntSort(), self._sort(ct))(b, i), ct)
        if k == "addr":
            p = term[1]
            if p[0] == "var":
                a = z3.Const(f"&{p[1]}@{self.k}", PTR)
            elif p[0] == "field":
                a = z3.Function(f"&{p[3]}.{p[2]}@{self.k}", PTR, PTR)(self.t(p[1]))
            elif p[0] == "deref":
                return self.t(p[1])
            else:
                a = self.padd(self.t(p[1]), self.int(p[2]))     # &a[i]: a + i, the same in every state
                if not _config().array_pointers:                  # (off: one function per state)
                    a = z3.Function(f"&[]@{self.k}", PTR, z3.IntSort(), PTR)(self.t(p[1]), self.int(p[2]))
            self.side.append(a != NULL)
            return a
        if k == "op":
            return self._op(term)
        if k == "cast":
            frm = fc.ctype(term[1])
            x = self.int(term[1])
            return c_convert(x, frm, term[2]) if isinstance(frm, CInt) else x
        if k == "ptradd" and not _config().array_pointers:
            return z3.Function(f"ptradd@{self.k}", PTR, z3.IntSort(), PTR)(self.t(term[1]), self.int(term[2]))
        if k == "ptradd":
            return self.padd(self.t(term[1]), self.int(term[2]))
        if k == "ctx":
            v = z3.Const(f"ctx.{term[1]}@{self.k}", PTR)
            self.side.append(v != NULL)
            return v
        if k in ("call", "opaque", "ghost"):
            ct = fc.ctype(term)
            return self._bound(self._sym(f"{k}.{term[1]}", self._sort(ct)), ct)
        raise Unsup(f"term {term}")

    def padd(self, b, k):
        """b + k elements (`&b[k]`, `p + k`): one function for every state, with its offset facts."""
        r = PADD(b, k)
        self.side += padd_facts(r, b, k)
        return r

    def int(self, term):
        e = self.t(term)
        if z3.is_bool(e):
            return z3.If(e, 1, 0)
        if e.sort() == PTR:
            raise Unsup(f"{text_of(term)} is a pointer")
        return e

    def cond(self, term):
        e = self.t(term)
        if z3.is_bool(e):
            return e
        if e.sort() == PTR:
            return e != NULL
        return e != 0

    def _op(self, term):
        _, op, a, b, ct = term
        if op == "!" and b is None:
            return z3.Not(self.cond(a))
        if op == "~" and b is None:
            return z3.Function("bnot", z3.IntSort(), z3.IntSort())(self.int(a))
        if op in ("&&", "||"):
            x, y = self.cond(a), self.cond(b)
            return z3.And(x, y) if op == "&&" else z3.Or(x, y)
        if op in _CMP_OPS:
            x, y = self.t(a), self.t(b)
            if z3.is_bool(x):
                x = z3.If(x, 1, 0)
            if z3.is_bool(y):
                y = z3.If(y, 1, 0)
            ta, tb = self.fc.ctype(a), self.fc.ctype(b)
            if ct is not None and isinstance(ta, CInt) and isinstance(tb, CInt) and x.sort() == z3.IntSort() == y.sort():
                common = arith_conv(ta, tb)           # C's usual arithmetic conversions
                x, y = c_convert(x, ta, common), c_convert(y, tb, common)
            if x.sort() != y.sort():
                raise Unsup(f"comparison of a pointer with an integer: {text_of(term)}")
            if x.sort() == PTR and _config().array_pointers:
                # two pointers in one allocation at one offset are the same pointer (true of all pointers)
                self.side.append(z3.Implies(z3.And(PBASE(x) == PBASE(y), POFF(x) == POFF(y)), x == y))
            if op in ("==", "!="):
                return (x == y) if op == "==" else (x != y)
            if x.sort() == PTR and not _config().array_pointers:
                return z3.Function(f"ptr{op}", PTR, PTR, z3.BoolSort())(x, y)
            if x.sort() == PTR:
                x, y = POFF(x), POFF(y)                # C orders pointers into one array by offset
            return {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op]
        if op == "-" and b is not None and _config().array_pointers:
            x, y = self.t(a), self.t(b)
            if x.sort() == PTR and y.sort() == PTR:
                return POFF(x) - POFF(y)               # pointer difference: elements between them
        x, y = self.int(a), self.int(b)
        ta, tb = self.fc.ctype(a), self.fc.ctype(b)
        if isinstance(ct, CInt) and op not in ("<<", ">>"):
            if isinstance(ta, CInt):
                x = c_convert(x, ta, ct)
            if isinstance(tb, CInt):
                y = c_convert(y, tb, ct)
        if op == "+":
            r = x + y
        elif op == "-":
            r = x - y
        elif op == "*":
            r = x * y
        elif op == "/":
            r = x / y
        elif op == "%":
            r = x % y
        elif op in ("<<", ">>") and b[0] == "int" and 0 <= b[1] < 64:
            r = x * (1 << b[1]) if op == "<<" else x / (1 << b[1])
        else:
            r = z3.Function(f"op{op}", z3.IntSort(), z3.IntSort(), z3.IntSort())(x, y)
        if isinstance(ct, CInt) and not ct.signed:
            r = r % (1 << ct.bits)          # unsigned arithmetic wraps
        return r


# ------------------------------------------------------------------ one solver per function


class Session:
    """One z3 solver for all VCs of a function (or of the well-formedness checks): every fact and
    every VC goal is asserted once, behind its own assumption literal (`Implies(lit, formula)`), and
    each VC is solved with `check(*lits)` (the pattern of smt.py). Relation instances are encoded
    once per (instance, copy of the state) and reused by every VC that needs them."""

    def __init__(self):
        self.s = z3.Solver()
        self.s.set("timeout", _TIMEOUT_MS)
        self.lits: dict = {}
        self.sides: list = []
        self.flushed: dict = {}
        self.n = 0

    def lit(self, key, make):
        b = self.lits.get(key)
        if b is None:
            f = make()
            b = z3.Bool(f"L{len(self.lits)}")
            self.s.add(z3.Implies(b, f))
            self.lits[key] = b
        return b

    def goal(self, formula):
        self.n += 1
        return self.lit(("goal", self.n), lambda: formula)

    def register(self, side: list):
        if not any(x is side for x in self.sides):
            self.sides.append(side)

    def check(self, lits):
        for side in self.sides:            # C type ranges, addresses are not NULL: always true
            k = id(side)
            done = self.flushed.get(k, 0)
            for f in side[done:]:
                self.s.add(f)
            self.flushed[k] = len(side)
        r = self.s.check(*lits)
        return r, (self.s.model() if r == z3.sat else None)


# ------------------------------------------------------------------ one function


class FnCheck:
    def __init__(self, chk: "Checker", lf, sess: "Session | None" = None):
        self.chk, self.spec, self.lf = chk, chk.spec, lf
        self.sess = sess or Session()
        self._encs: dict = {}
        self.written_vars: set = set()          # named variables / fields written so far (lexically)
        self.written_fields: set = set()
        self.dropped: list = []                 # (fact, line, call) facts a call invalidated
        self.epoch = 0                          # number of memory writes / calls so far (lexically)
        self.temp_epoch: dict = {}              # temporary -> epoch of its definition
        self.temps_all = set(lf.temps) if lf is not None else set()
        self.dead = dead_constant_stores(lf) if lf is not None else set()
        self.f = lf.name if lf is not None else ""
        self.defs: dict = {}
        self.calls: dict = {}
        self.ghost_types: dict = {}
        self._insts: dict = {}
        if lf is not None:
            self._collect_defs()

    def enc(self, k: int, rw: str = "") -> "Enc":
        """The encoder of copy k of the C state (cached: a term is encoded once per copy)."""
        e = self._encs.get((k, rw))
        if e is None:
            e = self._encs[(k, rw)] = Enc(self, k, rw)
            self.sess.register(e.side)
        return e

    # -- temporaries
    def _collect_defs(self):
        seen: dict = {}
        for s in self.lf.walk():
            x = getattr(s, "x", None)
            if isinstance(s, (If, While, Store, Return, Free)) or x is None or x not in self.lf.temps:
                continue
            sig = str(s)
            if x in seen and seen[x] != sig:
                self.defs[x] = None              # several different definitions: opaque
            elif x not in seen:
                seen[x] = sig
                self.defs[x] = s

    def atom(self, a):
        if isinstance(a, Lit):
            return ("int", a.value)
        if isinstance(a, Null):
            return ("null",)
        if isinstance(a, Str):
            return ("opaque", f"str@{id(a)}")
        if isinstance(a, Var):
            if a.name in self.lf.temps:
                return self.temp(a.name)
            return ("var", a.name)
        return None

    def temp(self, name, depth=0):
        s = self.defs.get(name)
        if s is None or depth > 30:
            return ("opaque", name)
        return self.def_term(s) or ("opaque", name)

    def place(self, s):
        b = self.atom(s.base)
        if b is None:
            return None
        if s.step == "->":
            return ("field", b, s.field, s.ctag)
        if s.step == ".":
            return ("field", ("addr", b), s.field, s.ctag)
        if s.step == "*":
            return deref(b)
        i = self.atom(s.index)
        return ("index", b, i) if i is not None else None

    def def_term(self, s):
        if isinstance(s, Assign):
            return self.atom(s.y)
        if isinstance(s, Load):
            p = self.place(s)
            return None if p is None else (("addr", p) if s.addr else p)
        if isinstance(s, Prim):
            y = self.atom(s.y)
            z = self.atom(s.z) if s.z is not None else None
            if y is None or (s.z is not None and z is None):
                return None
            return ("op", s.op, y, z, s.ctype)
        if isinstance(s, Cast):
            y = self.atom(s.y)
            if y is not None and y[0] == "int" and isinstance(s.ctype, CInt):
                v = z3.simplify(c_convert(z3.IntVal(y[1]), C_INT if y[1] < 2 ** 31 else CInt(64, False), s.ctype))
                if z3.is_int_value(v):
                    return ("int", v.as_long())
            return None if y is None else ("cast", y, s.ctype)
        if isinstance(s, AddrOf):
            return ("addr", ("var", s.y.name))
        if isinstance(s, PtrArith):
            b, o = self.atom(s.base), self.atom(s.offset)
            if b is not None and o is not None and s.sub:
                # `p - n`: the offset negated, in a signed type (an unsigned n must not wrap to a huge offset)
                o = ("op", "-", ("int", 0), o, CInt(64, True))
            return None if b is None or o is None else ("ptradd", b, o)
        if isinstance(s, Call):
            cid = f"{s.f}@{s.line}#{id(s)}"
            self.calls[cid] = s
            return ("call", cid)
        if isinstance(s, (Opaque, TableRead)):
            # a table element is some value of its element type, like an opaque value of that type
            return ("opaque", f"{s.x}@{s.line}")
        return None

    # -- C types
    def ctype(self, t):
        k = t[0]
        if k == "var":
            if t[1] == "<ret>":
                return self.lf.ret
            return self.lf.ctypes.get(t[1]) if self.lf is not None else None
        if k == "int":
            return C_INT
        if k == "null":
            return CPtr(CVoid())
        if k == "field":
            st = self.spec.struct(t[3])
            try:
                return st.field(t[2]) if st is not None else None
            except KeyError:
                return None
        if k in ("deref", "index"):
            b = self.ctype(t[1])
            return b.elem if isinstance(b, CPtr) else None
        if k == "addr":
            p = self.ctype(t[1])
            return CPtr(p if p is not None else CVoid())
        if k == "op":
            return t[4]
        if k == "cast":
            return t[2]
        if k == "ptradd":
            return self.ctype(t[1])
        if k == "call":
            s = self.calls.get(t[1])
            g = self.spec.funcs.get(s.f) if s is not None else None
            return g.ret if g is not None else None
        if k == "opaque":
            x = t[1].split("@")[0]
            return self.lf.ctypes.get(x) if self.lf is not None else None
        if k == "ctx":
            st = self.spec.struct(t[2])
            return CPtr(st if st is not None else CVoid())
        if k == "ghost":
            return t[2]
        return None

    def tag_for(self, base, fname):
        bt = self.ctype(base)
        if isinstance(bt, CPtr) and isinstance(bt.elem, CStruct):
            return bt.elem.name, base
        if isinstance(bt, CStruct):
            return bt.name, ("addr", base)
        tags = {st.name for st in self.spec.structs.values() if isinstance(st, CStruct)
                and any(n == fname for n, _ in st.fields)}
        if len(tags) == 1:
            return tags.pop(), base
        raise RefineError(f"cannot tell which struct `{text_of(base)}->{fname}` belongs to")

    def path_term(self, node, cbind):
        """A C-side sub-term of a relation, as a C term under the instance's bindings."""
        if isinstance(node, RL.Name):
            if node.id in cbind:
                return cbind[node.id]
            v = self.spec.consts.get(node.id, RL.BUILTIN_CONSTS.get(node.id))
            if v is not None:
                return ("int", v[0] if isinstance(v, tuple) else v)
            raise RefineError(f"unknown C name `{node.id}` (known: {', '.join(sorted(cbind))})")
        if isinstance(node, RL.Num):
            return ("int", node.value)
        if isinstance(node, RL.NullC):
            return ("null",)
        if isinstance(node, RL.Field):
            b = self.path_term(node.base, cbind)
            tag, b = self.tag_for(b, node.name)
            return ("field", b, node.name, tag)
        if isinstance(node, RL.Un) and node.op == "*":
            return deref(self.path_term(node.a, cbind))
        if isinstance(node, RL.Index):
            return ("index", self.path_term(node.base, cbind), self.path_term(node.index, cbind))
        raise RefineError(f"unsupported C term `{RL.show(node)}`")

    def pred_term(self, node, cbind):
        """A C-side predicate (a precondition, a fact) as a C term (mathematical integers: no C
        conversions)."""
        if isinstance(node, RL.Bin):
            a, b = self.pred_term(node.a, cbind), self.pred_term(node.b, cbind)
            if node.op == "=>":
                return ("op", "||", ("op", "!", a, None, None), b, None)
            if node.op == "<=>":
                return ("op", "==", ("op", "!", ("op", "!", a, None, None), None, None),
                        ("op", "!", ("op", "!", b, None, None), None, None), None)
            return ("op", node.op, a, b, None)
        if isinstance(node, RL.Un) and node.op == "!":
            return ("op", "!", self.pred_term(node.a, cbind), None, None)
        if isinstance(node, RL.Un) and node.op == "-":
            return ("op", "-", ("int", 0), self.pred_term(node.a, cbind), None)
        if isinstance(node, RL.BoolC):
            return ("int", int(node.value))
        if RL.is_rust(node):
            raise RefineError(f"`{RL.show(node)}`: a precondition is about C values only")
        return self.path_term(node, cbind)

    def elem_rel(self, base):
        """The element invariant of the slice / array a pointer term `base` points into."""
        o = self.owner(base)
        if o is None or o[0] is None:
            return None
        k = o[0].key
        if k[0] == "field":
            k = ("field", k[3], k[2])
        return self.spec.elem_inv.get(k)

    def elem_inst(self, rel, t):
        return Inst(("elem", t, rel.label), "inv", rel, None, {"x": t}, None, {}, None, "", rel.owner)

    def terms_of(self, inst: Inst) -> set:
        if inst.rel is None:
            return {inst.term} if inst.term is not None else set()
        out = set()
        for n in RL.nodes(inst.rel.ast):
            if RL.is_rust(n):
                continue
            if isinstance(n, (RL.Name, RL.Field, RL.Index)) or (isinstance(n, RL.Un) and n.op == "*"):
                if isinstance(n, RL.Name) and n.id not in inst.cbind:
                    continue
                try:
                    out.add(self.path_term(n, inst.cbind))
                except RefineError:
                    pass
        return out

    # -- bindings
    def var_bind(self) -> dict:
        b = {n: ("var", n) for n in self.lf.ctypes if n not in self.lf.temps}
        if self.lf.ret is not None and not isinstance(self.lf.ret, CVoid):
            b["ret"] = ("var", "<ret>")
        return b

    def resolve_ctx(self, name, tag):
        want = self.spec.struct(tag)
        if self.lf is not None and want is not None:
            def is_ptr_to(ct):
                return isinstance(ct, CPtr) and isinstance(ct.elem, CStruct) and ct.elem.name == want.name
            ct = self.lf.ctypes.get(name)
            if name not in self.lf.temps and is_ptr_to(ct):
                return ("var", name)
            params = [n for n, t in self.lf.params if is_ptr_to(t)]
            if len(params) == 1:
                return ("var", params[0])
            locs = [n for n, t in self.lf.ctypes.items() if n not in self.lf.temps and is_ptr_to(t)]
            if not params and len(locs) == 1:
                return ("var", locs[0])
        return ("ctx", name, tag)

    def context_of(self, tag, rel: Relation | None) -> dict:
        out = {}
        st = self.spec.struct(tag)
        fields = {n for n, _ in st.fields} if st else set()
        declared = self.spec.context.get(tag, {})
        names = set(declared)
        if rel is not None:
            for n in RL.nodes(rel.ast):
                if isinstance(n, RL.Name) and not n.primed and n.id not in fields and n.id != "self" \
                        and n.id not in self.spec.consts and n.id not in RL.BUILTIN_CONSTS:
                    names.add(n.id)
        for n in names:
            ctag = declared.get(n)
            if ctag is not None:
                st2 = self.spec.struct(ctag)
                ctag = st2.name if st2 else ctag
            else:
                used = {x.name for x in RL.nodes(rel.ast) if isinstance(x, RL.Field)
                        and isinstance(x.base, RL.Name) and x.base.id == n} if rel else set()
                cands = {s.name for s in self.spec.structs.values() if isinstance(s, CStruct)
                         and used and used <= {f for f, _ in s.fields}}
                if len(cands) != 1:
                    raise RefineError(f"context `{n}` of struct {tag}: say its struct under \"context\"")
                ctag = cands.pop()
            out[n] = self.resolve_ctx(n, ctag)
        return out

    # -- owners: which relation instance gives a C term its Rust value
    def owner(self, t):
        """(Inst, own) or None. own: the instance's Rust value is this term's Rust value."""
        key = t
        if key in self._insts:
            return self._insts[key]
        try:
            r = self._owner(t)
        except (RefineError, Unsup) as e:
            self.chk.unsup(self.f, 0, text_of(t), str(e))
            r = None
        self._insts[key] = r
        return r

    def slot_desc(self, f, n):
        text = self.spec.slot_types.get((f, n))
        if not text:
            return None
        try:
            return self.spec.desc(text)
        except RefineError as e:
            if (f, n) in self.spec.slot_rel:
                raise
            return None

    def _slot_inst(self, n):
        f = self.f
        d = self.slot_desc(f, n)
        if d is None and n != "ret" and (f, n) not in self.spec.slot_types and self.lf is not None \
                and n not in self.lf.temps and isinstance(self.lf.ctypes.get(n), CInt):
            # a C integer the proposal does not type (not relevant): it still exists in the Rust code,
            # with its default type (`int` -> i32)
            d = self.spec.desc(default_rust(self.lf.ctypes[n]))
        if d is None:
            return None
        rel = self.spec.slot_rel.get((f, n))
        cterm = ("var", "<ret>") if n == "ret" else ("var", n)
        if rel is None:
            idf = RL.identity(d, None, csort(self.ctype(cterm))) if self.ctype(cterm) is not None else None
            if idf is None:
                return None
        rnames = {}
        for (g, m), _ in self.spec.slot_types.items():
            if g == f and m != n:
                rnames[m] = (lambda m: lambda enc: (enc.rconst(f"{f}.{m}", self.slot_desc(f, m)),
                                                    self.slot_desc(f, m)))(m)
        own = "ret" if n == "ret" else n
        if rel is not None:
            primed = RL.primed_names(rel.ast)
            if n == "ret" and "ret" not in primed and "result" in primed:
                own = "result"
        return Inst(("slot", f, n), "slot", rel, d, self.var_bind(),
                    lambda enc: enc.rconst(f"{f}.{n}", d), rnames, cterm, own,
                    rel.owner if rel else f"{'result' if n == 'ret' else n} of {f} (identity)")

    def _field_inst(self, b, fname, tag):
        text = self.spec.field_types.get((tag, fname))
        rel = self.spec.field_rel.get((tag, fname))
        if not text:
            return None
        d = self.spec.desc(text)
        st = self.spec.struct(tag)
        term = ("field", b, fname, tag)
        if rel is None:
            ct = self.ctype(term)
            if ct is None or RL.identity(d, None, csort(ct)) is None:
                return None
        cbind = {g: ("field", b, g, tag) for g, _ in st.fields}
        cbind["self"] = b
        cbind.update(self.context_of(tag, rel))
        rnames = {}
        for (t2, g), gt in self.spec.field_types.items():
            if t2 == tag and g != fname:
                rnames[g] = (lambda g, gt: lambda enc: (enc.rfield(tag, g, self.spec.desc(gt))(enc.t(b)),
                                                        self.spec.desc(gt)))(g, gt)
        return Inst(("field", b, fname, tag), "field", rel, d, cbind,
                    lambda enc: enc.rfield(tag, fname, d)(enc.t(b)), rnames, term, fname,
                    rel.owner if rel else f"field {fname} of struct {tag} (identity)")

    def index_base(self, p):
        """The C array B a pointer p is declared an index into: p (a field or a variable) has the
        relation `p' == p - B` or `p == B + p'` (either way round, either operand order of `+`), so
        its Rust value is p's offset in B. -> B's C term (bound as the relation binds its names), or None."""
        if p[0] == "field":
            rel = self.spec.field_rel.get((p[3], p[2]))
            name = p[2]
            st = self.spec.struct(p[3]) if rel is not None else None
            cbind = {g: ("field", p[1], g, p[3]) for g, _ in st.fields} if st is not None else {}
        elif p[0] == "var":
            rel = self.spec.slot_rel.get((self.f, p[1]))
            name, cbind = p[1], (self.var_bind() if rel is not None else {})
        else:
            return None
        if rel is None:
            return None
        n = rel.ast
        if not (isinstance(n, RL.Bin) and n.op == "=="):
            return None

        def me(x, primed):
            return isinstance(x, RL.Name) and x.primed == primed and x.id == name

        b = None
        for lhs, rhs in ((n.a, n.b), (n.b, n.a)):
            if me(lhs, True) and isinstance(rhs, RL.Bin) and rhs.op == "-" and me(rhs.a, False):
                b = rhs.b                                   # p' == p - B
            elif me(lhs, False) and isinstance(rhs, RL.Bin) and rhs.op == "+":
                if me(rhs.b, True):
                    b = rhs.a                               # p == B + p'
                elif me(rhs.a, True):
                    b = rhs.b                               # p == p' + B
            if b is not None:
                break
        if b is None or RL.is_rust(b):
            return None
        try:
            return self.path_term(b, cbind)
        except (RefineError, Unsup):
            return None

    def index_elem_inst(self, t):
        """`*(p + k)` with p declared an index into the C array B (`p' == p - B`) and B's Rust value a
        sequence: element p' + k of it, identity under the element type (the read of `B[p' + k]`)."""
        q, offs = t[1], []
        while q[0] == "ptradd":
            offs.append(q[2])
            q = q[1]
        b = self.index_base(q)
        if b is None:
            return None
        ob, pi, ct = self.owner(b), self.owner(q), self.ctype(t)
        if ob is None or pi is None or not ob[1] or ob[0] is None or ob[0].desc.kind != "seq" \
                or ob[0].desc.inner is None or not isinstance(ct, CInt):
            return None
        seq, idx = ob[0], pi[0]
        return Inst(("ielem", t), "elem", None, seq.desc.inner, {},
                    lambda enc: RL.elem(enc.rw)(seq.rust(enc), idx.rust(enc) + sum((enc.int(o) for o in offs), z3.IntVal(0))),
                    {}, t, "", f"elements of {text_of(b)} at index {text_of(q)}' (identity)")

    def _owner(self, t):
        k = t[0]
        f = self.f
        if k == "var":
            n = "ret" if t[1] == "<ret>" else t[1]
            g = self.spec.member.get((f, n))
            if g is not None:
                return self.group_inst(g), False
            i = self._slot_inst(n)
            return (i, True) if i is not None else None
        if k == "field":
            i = self._field_inst(t[1], t[2], t[3])
            return (i, True) if i is not None else None
        if k in ("deref", "index"):
            el = self.view_elem_inst(t)
            if el is not None:
                return el, True
        if k == "deref" and _config().array_pointers:
            el = self.index_elem_inst(t)
            if el is not None:
                return el, True
        if k == "deref" and t[1][0] == "var":
            p = t[1][1]
            g = self.spec.member.get((f, p))
            if g is not None:
                return self.group_inst(g), False
            if (f, p) in self.spec.slot_rel:
                return self._slot_inst(p), False
            d = self.slot_desc(f, p)
            if d is not None and d.kind == "ptr" and d.inner is not None:
                ct = self.ctype(t)
                if ct is None or RL.identity(d.inner, None, csort(ct)) is None:
                    return None
                return Inst(("deref", f, p), "deref", None, d.inner, {},
                            lambda enc: enc.rconst(f"{f}.*{p}", d.inner), {}, t, "",
                            f"*{p} of {f} (identity)"), True
            return None
        if k == "call":
            s = self.calls.get(t[1])
            if s is None or s.f not in self.spec.order:
                return None
            return self.call_ret_inst(s, t), True
        if k == "index":
            # an element of a slice / Vec of scalars: identity, element by element (bounds are out
            # of scope); its Rust value is the element of the base's Rust value at that index
            o = self.owner(t[1])
            ct = self.ctype(t)
            if o is None or not o[1] or o[0] is None or o[0].desc.kind != "seq" or o[0].desc.inner is None \
                    or not isinstance(ct, CInt):
                return None
            base, ed, idx = o[0], o[0].desc.inner, t[2]
            return Inst(("elem", t), "elem", None, ed, {},
                        lambda enc: z3.Function(f"elem'{enc.rw}", RL.SEQ, z3.IntSort(), z3.IntSort())(
                            base.rust(enc), enc.int(idx)), {}, t, "", f"elements of {text_of(t[1])} (identity)"), True
        return None

    # -- slice views of groups (`v' == a[lo..hi]`, design-sequences.md)
    def views(self) -> list:
        """[(group, View, C base term, lo C term, hi C term)] of this function's groups."""
        if not hasattr(self, "_views"):
            self._views = []
            for g in self.spec.groups.get(self.f, []):
                for v in RL.views(g.rel.ast):
                    try:
                        cb = self.var_bind()
                        self._views.append((g, v, self.path_term(v.base, cb), self.pred_term(v.lo, cb),
                                            self.pred_term(v.hi, cb)))
                    except (RefineError, Unsup) as e:
                        self.chk.unsup(self.f, 0, RL.show(v), str(e))
        return self._views

    def view_of(self, base):
        for x in self.views():
            if x[2] == base:
                return x
        return None

    def view_elem_inst(self, t):
        """`a[i]` / `*a` with `a` the base of a view of group g: element i - lo of the group's Rust
        value, identity under the element types. A member pointer read without a view: a note."""
        base = t[1]
        idx = t[2] if t[0] == "index" else ("int", 0)
        x = self.view_of(base)
        if x is None:
            # only indexing (`a[i]`) reads a sequence element; `*length` is a scalar behind a pointer
            if t[0] == "index" and base[0] == "var" and (self.f, base[1]) in self.spec.member \
                    and isinstance(self.ctype(t), CInt):
                g = self.spec.member[(self.f, base[1])]
                self.chk.note(f"{self.f}: {text_of(t)} reads an element of group ({', '.join(g.members)}), "
                              f"whose relation does not say where the elements are: with "
                              f"`{g.rname}' == {base[1]}[0..n]` they are checked element by element")
            return None
        g, v, _, lo, _ = x
        ed = g.desc.inner
        if ed is None or not isinstance(self.ctype(t), CInt):
            return None
        gi = self.group_inst(g)
        return Inst(("velem", t), "elem", None, ed, {},
                    lambda enc: RL.elem(enc.rw)(gi.rust(enc), enc.int(idx) - enc.int(lo)), {}, t, "",
                    f"elements of {g.rname}' (identity, view {RL.show(v)})")

    def group_inst(self, g: Group, cbind=None, key=None, rust=None):
        f = g.func
        return Inst(key or ("group", f, g.members), "group", g.rel, g.desc,
                    cbind if cbind is not None else self.var_bind(),
                    rust or (lambda enc: enc.rconst(f"{f}.{g.rname}", g.desc)), {}, None, g.rname,
                    g.rel.owner)

    def call_ret_inst(self, s, t):
        g = s.f
        d = self.slot_desc(g, "ret")
        if d is None:
            return None
        rel = self.spec.slot_rel.get((g, "ret"))
        if rel is None and RL.identity(d, None, csort(self.ctype(t))) is None:
            return None
        cbind = self.call_bind(s)
        cbind["ret"] = t
        cid = t[1]
        return Inst(("callret", cid), "call", rel, d, cbind, lambda enc: enc.rconst(f"{cid}.ret", d),
                    self.call_rnames(s, exclude="ret"), t, "ret",
                    rel.owner if rel else f"result of {g} (identity)")

    def call_bind(self, s) -> dict:
        names = self.spec.order.get(s.f, [])
        return {n: self.atom(a) for n, a in zip(names, s.args) if self.atom(a) is not None}

    def call_rnames(self, s, exclude) -> dict:
        out = {}
        names = self.spec.order.get(s.f, [])
        for n, a in zip(names, s.args):
            if n == exclude:
                continue
            d = self.slot_desc(s.f, n)
            if d is None:
                continue
            at = self.atom(a)
            o = self.owner(at) if at is not None else None
            if o is not None and o[1] and o[0].desc is not None and o[0].desc.sort == d.sort:
                out[n] = (lambda inst: lambda enc: (inst.rust(enc), inst.desc))(o[0])
            else:
                out[n] = (lambda n, d: lambda enc: (enc.rconst(f"{s.f}@{s.line}.{n}", d), d))(n, d)
        return out

    def callee_param_inst(self, s, n):
        g = s.f
        d = self.slot_desc(g, n)
        if d is None:
            return None
        rel = self.spec.slot_rel.get((g, n))
        names = self.spec.order.get(g, [])
        i = names.index(n)
        at = self.atom(s.args[i]) if i < len(s.args) else None
        if at is None:
            return None
        if rel is None:
            ct = self.ctype(at)
            if ct is None or RL.identity(d, None, csort(ct)) is None:
                return None
        cbind = self.call_bind(s)
        return Inst(("callparam", id(s), n), "slot", rel, d, cbind,
                    lambda enc: enc.rconst(f"{g}@{s.line}.{n}", d), self.call_rnames(s, exclude=n), at, n,
                    rel.owner if rel else f"parameter {n} of {g} (identity)")

    # -- an instance as a formula
    def formula(self, inst: Inst, enc: Enc, rv=None):
        if inst.kind == "inv":
            return RL.formula(inst.rel.ast, _Env(self, enc, inst, None))
        r = rv if rv is not None else inst.rust(enc)
        parts = [RL.axioms(inst.desc, r)]
        if inst.rel is None:
            ct = self.ctype(inst.term)
            c = enc.t(inst.term)
            signed8 = ct.signed if isinstance(ct, CInt) and ct.bits == 8 else None
            parts.append(RL.identity(inst.desc, c, csort(ct), signed8)(r))
        else:
            parts.append(RL.formula(inst.rel.ast, _Env(self, enc, inst, r)))
        return z3.And(*parts)

    def noalias(self, inst, enc):
        """The members of a group are separate C objects (the parts of one Rust value): their
        pointers do not alias (a fact, never a goal)."""
        ptrs = [enc.t(inst.cbind[m]) for m in self._group_members(inst)
                if m in inst.cbind and isinstance(self.ctype(inst.cbind[m]), CPtr)]
        return z3.Distinct(*ptrs) if len(ptrs) > 1 else z3.BoolVal(True)

    def _group_members(self, inst) -> tuple:
        k = inst.key
        return k[2] if k[0] == "group" else k[2] if k[0] == "callgroup" else ()

    def inv_insts(self, t, dirty) -> list:
        """Struct invariants of the object a pointer term points to (unless dirty)."""
        ct = self.ctype(t)
        out = []
        if isinstance(ct, CPtr) and isinstance(ct.elem, CStruct) and ct.elem.name in self.spec.struct_inv \
                and ct.elem.name not in dirty:
            tag = ct.elem.name
            rel = self.spec.struct_inv[tag]
            st = self.spec.struct(tag)
            cbind = {g: ("field", t, g, tag) for g, _ in st.fields}
            cbind["self"] = t
            cbind.update(self.context_of(tag, rel))
            rnames = {}
            for (t2, g), gt in self.spec.field_types.items():
                if t2 == tag:
                    rnames[g] = (lambda g, gt: lambda enc: (enc.rfield(tag, g, self.spec.desc(gt))(enc.t(t)),
                                                            self.spec.desc(gt)))(g, gt)
            out.append(Inst(("inv", t), "inv", rel, None, cbind, None, rnames, None, "", rel.owner))
        return out

    # -- facts
    def facts(self, enc: Enc, seeds, conds, dirty, bases=(), depth=3):
        """The facts of a VC: relation instances of the terms involved (closed under the terms their
        relations mention), invariants, enclosing conditions, accessed pointers are not NULL (C type
        ranges are background facts of the session). Returns (assumption literals, instances, terms)."""
        insts: dict = {}
        seen: set = set()
        frontier = set()
        for s in list(seeds) + [c for c, _ in conds]:
            frontier |= set(subterms(s))
        for _ in range(depth):
            new = set()
            for t in frontier:
                if t in seen:
                    continue
                seen.add(t)
                o = self.owner(t)
                if o is not None and o[0] is not None and o[0].key not in insts:
                    insts[o[0].key] = o[0]
                    for x in self.terms_of(o[0]):
                        new |= set(subterms(x))
                for iv in self.inv_insts(t, dirty):
                    if iv.key not in insts:
                        insts[iv.key] = iv
                        for x in self.terms_of(iv):
                            new |= set(subterms(x))
                if t[0] in ("index", "deref") and t[1][0] != "addr":
                    er = self.elem_rel(t[1])
                    if er is not None:
                        iv = self.elem_inst(er, t)       # every element read satisfies it
                        insts.setdefault(iv.key, iv)
            frontier = new - seen
        for g in self.spec.groups.get(self.f, []):
            if g.inv is not None and ("G", g.members) not in dirty and any(
                    ("var", m) in seen or ("deref", ("var", m)) in seen for m in g.members):
                inv = Inst(("ginv", g.members), "inv", g.inv, None, self.var_bind(), None,
                           {g.rname: (lambda g: lambda e: (e.rconst(f"{g.func}.{g.rname}", g.desc), g.desc))(g)})
                insts[inv.key] = inv
        sess, k = self.sess, (enc.k, enc.rw)
        lits = []
        for inst in insts.values():
            lits.append(sess.lit(("inst", inst.key, k), lambda inst=inst: self.formula(inst, enc)))
            if inst.kind == "group":
                lits.append(sess.lit(("noalias", inst.key, k), lambda inst=inst: self.noalias(inst, enc)))
        for c, pol in conds:
            lits.append(sess.lit(("cond", c, pol, k), lambda c=c, pol=pol: enc.cond(c) if pol else z3.Not(enc.cond(c))))
        for b in bases:
            lits.append(sess.lit(("nonnull", b, k), lambda b=b: enc.t(b) != NULL))
        return lits, insts, seen


# ------------------------------------------------------------------ the checker


class Checker:
    def __init__(self, spec: Spec):
        self.spec = spec
        self.conflicts: list = []
        self.unsupported: list = []
        self.notes: list = []
        self.stats: dict = {}
        self._unsup_seen = set()
        self._w = itertools.count(1)
        self.wf = Session()
        self.straight_line = True
        self._bounds_noted: set = set()          # (function, element term) already noted

    def unsup(self, f, line, text, why):
        k = (f, text, why)
        if k in self._unsup_seen:
            return
        self._unsup_seen.add(k)
        self.unsupported.append(f"{f}:{line} `{text}`: {why}" if f else f"{text}: {why}")

    def stat(self, vc, what):
        d = self.stats.setdefault(vc, {"checked": 0, "failed": 0, "unknown": 0})
        d[what] += 1

    def note(self, text):
        if text not in self.notes:
            self.notes.append(text)

    def conflict(self, vc, f, line, text, rels, msg, cex):
        seen, rr = set(), []
        for r in rels:
            if r is not None and r.label not in seen:
                seen.add(r.label)
                rr.append(r.ref)
        self.conflicts.append(Conflict(f"V{len(self.conflicts) + 1}", vc, f, line, text, rr, msg, cex))
        self.stat(vc, "failed")

    # -- VC1: well-formedness of each relation
    def wellformed(self):
        sp = self.spec
        for r in sp.relations:
            if r.kind == "invariant":
                self._wf_invariant(r)
                continue
            if r.kind in ("requires", "elements"):
                continue
            try:
                fc, inst = self._generic_inst(r)
            except (RefineError, Unsup) as e:
                self.unsup("", 0, r.owner, str(e))
                continue
            if inst is None:
                continue
            self.stat("VC1", "checked")
            enc = fc.enc(1)
            try:
                w1, w2 = enc.rconst(f"{r.label}.w1", inst.desc), enc.rconst(f"{r.label}.w2", inst.desc)
                p1 = self.wf.goal(fc.formula(inst, enc, w1))
                p2 = self.wf.goal(fc.formula(inst, enc, w2))
                diff = self.wf.goal(RL.differ(inst.desc, w1, w2, RL.mentions_cap(r.ast)))
            except (RefineError, Unsup) as e:
                self.unsup("", 0, r.owner, str(e))
                continue
            where = inst.key[1] if inst.kind != "field" else ""
            res, _ = self.wf.check([p1])
            if res == z3.unsat:
                self.conflict("VC1", where, 0, r.text, [r],
                              f"the relation of {r.owner} is unsatisfiable: no C value has a Rust value", {})
                continue
            res, m = self.wf.check([p1, p2, diff])
            if res == z3.sat:
                names = self._ptr_names(m)
                cs = self.render(m, [(enc, fc.terms_of(inst))], names)
                self.conflict("VC1", where, 0, r.text, [r],
                              f"the relation of {r.owner} does not determine the Rust value: for the same "
                              f"C state both {self.rval(m, w1, inst.desc, names)} and "
                              f"{self.rval(m, w2, inst.desc, names)} satisfy it", {"C": cs})
            elif res == z3.unknown:
                self.stat("VC1", "unknown")
                self.unsup("", 0, r.owner, "solver gave up on the functionality check")
            else:
                self._totality(r, fc, inst, enc)
        for f, gs in sp.groups.items():
            lf = sp.funcs.get(f)
            if lf is not None and any(RL.views(g.rel.ast) for g in gs):
                self._wf_views(FnCheck(self, lf, self.wf))

    def _wf_views(self, fc):
        """VC1 for the elements of a slice view: every C element value has a Rust element (the
        element type can hold the C element type; C char data and u8/i8 are the same byte)."""
        for g, v, base, _, _ in fc.views():
            ed, bt = g.desc.inner, fc.ctype(base)
            if ed is None or not isinstance(bt, CPtr) or not isinstance(bt.elem, CInt) or ed.bounds is None:
                continue
            ct = bt.elem
            self.stat("VC1", "checked")
            if ed.byte and ct.bits == 8:
                continue
            lo, hi = c_bounds(ct)
            if ed.bounds[0] <= lo and hi <= ed.bounds[1]:
                continue
            bad = hi if hi > ed.bounds[1] else lo
            self.conflict("VC1", fc.f, 0, g.rel.text, [g.rel],
                          f"the elements of group ({', '.join(g.members)}) of {fc.f} are not total: "
                          f"{text_of(base)} points to C {ct} elements, but {g.rtype} has {ed.text} "
                          f"elements, which cannot hold e.g. {bad}", {"C": {f"{text_of(base)}[k]": str(bad)}})

    def bounds_notes(self, fc, s, conds, dirty):
        """Soft note: an element of a slice view read or written where the facts do not establish
        index < hi (Rust panics on that access; it is not a conflict, design-sequences.md §2.2).
        Only the upper bound: the index's Rust type (usize) is the type layer's business."""
        if not fc.views():
            return
        terms = set()
        for t in self._stmt_terms(fc, s):
            terms |= set(subterms(t))
        for t in sorted(terms, key=str):
            if t[0] not in ("index", "deref"):
                continue
            x = fc.view_of(t[1])
            if x is None or (fc.f, t) in self._bounds_noted:
                continue
            g, v, _, lo, hi = x
            idx = t[2] if t[0] == "index" else ("int", 0)
            below = ("op", "<", ("op", "-", idx, lo, None), ("op", "-", hi, lo, None), None)
            enc = fc.enc(1)
            try:
                lits, _, _ = fc.facts(enc, [t, below], conds, dirty, [])
                res, _ = fc.sess.check(lits + [fc.sess.lit(("inbounds", t, id(s)), lambda: z3.Not(enc.cond(below)))])
            except (RefineError, Unsup, z3.Z3Exception):
                continue
            if res == z3.sat:
                self._bounds_noted.add((fc.f, t))
                self.note(f"{fc.f} ({self._where(s.line)}) `{s.text}`: {text_of(t)} is element "
                          f"{text_of(idx)} of {g.rname}' ({RL.show(v)}), but the facts here do not establish "
                          f"{text_of(idx)} < {RL.show(v.hi)}: Rust panics if it is out of range")

    @staticmethod
    def _stmt_terms(fc, s) -> list:
        """The C terms a statement reads or writes (for the bounds notes)."""
        out = []
        if isinstance(s, Store):
            p = fc.place(s)
            out += [p] if p is not None else []
            v = fc.atom(s.v) if s.v is not None else None
            out += [v] if v is not None else []
        elif isinstance(s, Call):
            out += [a for a in (fc.atom(x) for x in s.args) if a is not None]
        elif isinstance(s, Return):
            y = fc.atom(s.y) if s.y is not None else None
            out += [y] if y is not None else []
        elif isinstance(s, (Assign, Load, Prim, Cast, AddrOf, PtrArith)):
            t = fc.def_term(s)
            out += [t] if t is not None else []
        return out

    def _totality(self, r: Relation, fc, inst: Inst, enc):
        """For a relation under an invariant (struct or group) and for every group: each C state the
        invariant (and the C types) allow has a Rust value satisfying the relation and the Rust
        type's own constraints (ranges, references not NULL, len <= cap for Vec)."""
        inv = None
        if inst.kind == "field":
            ivs = fc.inv_insts(inst.cbind["self"], set())
            inv = ivs[0] if ivs else None
            if inv is None:
                return
        elif inst.kind == "group":
            g = next(g for g in self.spec.groups[inst.key[1]] if g.rel is r)
            if g.inv is not None:
                inv = Inst(("ginv", g.members), "inv", g.inv, None, fc.var_bind(), None,
                           {g.rname: (lambda g: lambda e: (e.rconst(f"{g.func}.{g.rname}", g.desc), g.desc))(g)})
        else:
            return
        self.stat("VC1", "checked")
        try:
            facts = [self.wf.goal(fc.formula(inv, enc))] if inv is not None else []
            if inst.kind == "group":
                facts.append(self.wf.goal(fc.noalias(inst, enc)))
            # the other relations the invariant / relation mention (e.g. t->nil's) are facts too
            for x in fc.terms_of(inst) | (fc.terms_of(inv) if inv is not None else set()):
                for t in subterms(x):
                    o = fc.owner(t)
                    if o is not None and o[0] is not None and o[0].key != inst.key and o[0].kind != "group":
                        facts.append(self.wf.goal(fc.formula(o[0], enc)))
            q, side = RL.exists_qf(inst.desc, lambda w: z3.And(fc.formula(inst, enc, w),
                                                               RL.rust_invariant(inst.desc, w)))
            g = self.wf.goal(z3.And(*side, z3.Not(q)))
        except (RefineError, Unsup) as e:
            self.unsup("", 0, r.owner, f"totality: {e}")
            return
        res, m = self.wf.check(facts + [g])
        if res == z3.sat:
            terms = set()
            for x in fc.terms_of(inst) | (fc.terms_of(inv) if inv is not None else set()):
                terms |= set(subterms(x))
            self.conflict("VC1", inst.key[1] if inst.kind != "field" else "", 0, r.text,
                          [r] + ([inv.rel] if inv is not None else []),
                          f"the relation of {r.owner} is not total: a C state that the C types"
                          f"{' and ' + inv.rel.label + ' (' + inv.rel.owner + ')' if inv is not None else ''} allow has "
                          f"no Rust value of type {inst.desc.text}"
                          f"{' (a Vec has len <= cap)' if inst.desc.kind == 'seq' and inst.desc.growable else ''}"
                          f"{_ptr_index_hint(r)}",
                          {"C": self.render(m, [(enc, terms)])})
        elif res == z3.unknown:
            self.stat("VC1", "unknown")
            self.unsup("", 0, r.owner, "solver gave up on the totality check")

    def _wf_invariant(self, r: Relation):
        for tag, rel in self.spec.struct_inv.items():
            if rel is r:
                fc = FnCheck(self, None, self.wf)
                base = ("ghost", f"self.{tag}", CPtr(self.spec.struct(tag)))
                try:
                    inv = fc.inv_insts(base, set())
                    if not inv:
                        return
                    enc = fc.enc(1)
                    lits = [self.wf.goal(fc.formula(inv[0], enc))]
                    for x in fc.terms_of(inv[0]):
                        o = fc.owner(x)
                        if o is not None and o[0] is not None:
                            lits.append(self.wf.goal(fc.formula(o[0], enc)))
                except (RefineError, Unsup) as e:
                    self.unsup("", 0, r.owner, str(e))
                    return
                self.stat("VC1", "checked")
                res, _ = self.wf.check(lits)
                if res == z3.unsat:
                    self.conflict("VC1", "", 0, r.text, [r],
                                  f"the {r.owner} contradicts the field relations: every VC would hold vacuously", {})

    def _generic_inst(self, r: Relation):
        sp = self.spec
        for (tag, f), rel in sp.field_rel.items():
            if rel is r:
                fc = FnCheck(self, None, self.wf)
                base = ("ghost", f"self.{tag}", CPtr(sp.struct(tag)))
                return fc, fc._field_inst(base, f, tag)
        for (f, n), rel in sp.slot_rel.items():
            if rel is r:
                fc = FnCheck(self, sp.funcs[f], self.wf)
                return fc, fc._slot_inst(n)
        for f, gs in sp.groups.items():
            for g in gs:
                if g.rel is r:
                    fc = FnCheck(self, sp.funcs[f], self.wf)
                    return fc, fc.group_inst(g)
        return None, None

    # -- rendering counterexamples
    def rval(self, m, x, d: RDesc, names=None) -> str:
        names = names if names is not None else self._ptr_names(m)
        v = m.eval(x, model_completion=True)
        if d.kind == "int":
            return str(v)
        if d.kind == "ptr":
            return names(v)
        if d.kind == "seq":
            return f"[len {m.eval(RL.LEN(x), model_completion=True)}, cap {m.eval(RL.CAP(x), model_completion=True)}]"
        if d.kind == "opt":
            if z3.is_true(m.eval(d.is_(0, x), model_completion=True)):
                return "None"
            return f"Some({self.rval(m, d.acc(1, x), d.inner, names)})"
        if d.kind == "res":
            if z3.is_true(m.eval(d.is_(0, x), model_completion=True)):
                return f"Ok({self.rval(m, d.acc(0, x), d.inner, names)})"
            return f"Err({self.rval(m, d.acc(1, x), d.err, names)})"
        if d.kind == "enum":
            return str(v)
        if d.kind == "unit":
            return "()"
        return str(v)

    def _ptr_names(self, m):
        table = {}
        null = m.eval(NULL, model_completion=True)

        def name(v):
            if v.eq(null):
                return "NULL"
            for k, n in table.items():
                if k.eq(v):
                    return n
            n = f"p{len(table) + 1}"
            table[v] = n
            return n
        if not hasattr(m, "_names"):
            pass
        return name

    def render(self, m, encs, names=None) -> dict:
        """{C place: value} of the terms of each (enc, terms) pair."""
        names = names or self._ptr_names(m)
        out = {}
        for enc, terms in encs:
            for t in sorted(terms, key=lambda t: text_of(t)):
                if t[0] not in ("var", "field", "deref", "index", "ctx"):
                    continue
                try:
                    v = m.eval(enc.t(t), model_completion=True)
                except Exception:
                    continue
                out[text_of(t)] = names(v) if v.sort() == PTR else str(v)
        return out

    # -- per function
    def function(self, lf):
        fc = FnCheck(self, lf)
        entry = []
        for r in self.spec.requires.get(lf.name, []):
            try:
                entry.append((fc.pred_term(r.ast, fc.var_bind()), True))
            except (RefineError, Unsup) as e:
                self.unsup(lf.name, 0, r.owner, str(e))
        self.walk(fc, lf.body, entry, set())

    @staticmethod
    def _returns(block) -> bool:
        return bool(block) and isinstance(block[-1], Return)

    @staticmethod
    def _fresh(fc, atoms, seen=None) -> bool:
        """The temporaries an expansion uses were all defined since the last memory write (so the
        expanded term still denotes the value they hold)."""
        seen = seen if seen is not None else set()
        for a in atoms:
            if not isinstance(a, Var) or a.name not in fc.lf.temps or a.name in seen:
                continue
            seen.add(a.name)
            if fc.temp_epoch.get(a.name) != fc.epoch:
                return False
            d = fc.defs.get(a.name)
            if d is not None and not Checker._fresh(fc, [getattr(d, k, None) for k in ("y", "z", "base", "index", "offset")], seen):
                return False
        return True

    def stmt_facts(self, fc, s) -> list:
        """What a statement establishes for the statements after it in the same block:
        x == e for x := e, place == v for a store (unless e / v reads what was written). A statement
        on values the layer does not model (structs, floats) establishes nothing."""
        try:
            return self._stmt_facts(fc, s)
        except (Unsup, RefineError):
            return []

    def _stmt_facts(self, fc, s) -> list:
        lf = fc.lf
        if isinstance(s, (Assign, Load, Prim, Cast, AddrOf, PtrArith, Call)) and getattr(s, "x", None) \
                and s.x not in lf.temps:
            t = fc.def_term(s)
            if t is None or t[0] == "opaque" or ("var", s.x) in set(subterms(t)):
                return []
            if not self._fresh(fc, [getattr(s, k, None) for k in ("y", "z", "base", "index", "offset")]):
                return []
            if csort(fc.ctype(("var", s.x)) or C_INT) != csort(fc.ctype(t) or C_INT):
                return []
            return [(("op", "==", ("var", s.x), t, C_INT), True)]
        if isinstance(s, Store) and s.v is not None and s.step != "[]":
            place, v = fc.place(s), fc.atom(s.v)
            if place is None or v is None or v[0] == "opaque":
                return []
            if not self._fresh(fc, [s.v, s.base, s.index]):
                return []
            for t in subterms(v):
                if (place[0] == "field" and t[0] == "field" and t[2] == place[2]) or \
                        (place[0] == "deref" and t[0] in ("deref", "index")):
                    return []
            try:
                if csort(fc.ctype(place)) != csort(fc.ctype(v) or C_INT):
                    return []
            except Unsup:
                return []
            return [(("op", "==", place, v, C_INT), True)]
        return []

    def walk(self, fc: FnCheck, body, conds, dirty):
        alive = list(conds)
        pf = _config().path_facts            # off: no straight-line or enclosing-condition facts
        for s in body:
            if isinstance(s, If):
                c = fc.atom(s.cond) if s.cond is not None and not s.text.startswith("switch") else None
                if c is not None:
                    self.vc_cond(fc, s, c, alive, dirty)
                d1, d2 = set(dirty), set(dirty)
                self.walk(fc, s.then, alive + ([(c, True)] if c is not None and pf else []), d1)
                self.walk(fc, s.els, alive + ([(c, False)] if c is not None and pf else []), d2)
                dirty |= d1 | d2
                alive = [x for x in alive if not any(self.kills(fc, y, x[0]) for y in fc.lf.walk(s.then + s.els))]
                if c is not None and not s.text.startswith("switch") and pf:
                    # `if (c) return ...;` in this block: !c holds for the rest of the block
                    if self._returns(s.then) and not self._returns(s.els):
                        if not s.els:
                            alive.append((c, False))
                    elif self._returns(s.els) and not s.then:
                        alive.append((c, True))
                continue
            if isinstance(s, While):
                c = fc.atom(s.cond) if s.cond is not None else None
                inner = set(dirty) | self.stores(fc, s.body)
                if c is not None:
                    self.vc_cond(fc, s, c, [x for x in alive if not any(self.kills(fc, y, x[0]) for y in fc.lf.walk(s.body))], inner)
                body_alive = [x for x in alive if not any(self.kills(fc, y, x[0]) for y in fc.lf.walk(s.body))]
                self.walk(fc, s.body, body_alive + ([(c, True)] if c is not None and pf else []), inner)
                dirty |= inner
                alive = body_alive
                continue
            try:
                self.bounds_notes(fc, s, alive, dirty)
                self.statement(fc, s, alive, dirty)
            except (RefineError, Unsup) as e:
                self.unsup(fc.f, s.line, s.text, str(e))
            except z3.Z3Exception as e:
                self.unsup(fc.f, s.line, s.text, f"z3: {e}")
            except Exception as e:                 # never drop a statement silently
                self.unsup(fc.f, s.line, s.text, f"internal error: {type(e).__name__}: {e}")
            new = self.stmt_facts(fc, s) if self.straight_line and pf else []
            x = getattr(s, "x", None)
            if x is not None and x in fc.lf.temps:
                fc.temp_epoch[x] = fc.epoch
            if isinstance(s, (Call, Free, Store)) or (isinstance(s, Opaque) and s.x is None):
                fc.epoch += 1
            if isinstance(s, (Call, Free)) or (isinstance(s, Opaque) and s.x is None):
                fc.dropped += [(x[0], s.line, getattr(s, "f", "") or s.text) for x in alive
                               if self.kills(fc, s, x[0])]
            alive = [x for x in alive if not self.kills(fc, s, x[0])]
            alive += new
            x = getattr(s, "x", None)
            if x is not None and not isinstance(s, (If, While)):
                fc.written_vars.add(x)
            if isinstance(s, Store) and s.step in ("->", "."):
                fc.written_fields.add((s.ctag, s.field))
            if isinstance(s, Call) and s.f in self.spec.funcs:
                dirty.clear()                      # invariants hold again after a call
            dirty |= self.stores(fc, [s])

    def stores(self, fc, body) -> set:
        out = set()
        for s in fc.lf.walk(body):
            if isinstance(s, Store):
                if s.step in ("->", "."):
                    out.add(s.ctag)
                elif isinstance(s.base, Var):
                    g = self.spec.member.get((fc.f, s.base.name))
                    if g is not None:
                        out.add(("G", g.members))
            if isinstance(s, Opaque) and s.x is None:
                out |= set(self.spec.struct_inv)   # an unseen write to memory
        return out

    def kills(self, fc, s, cond) -> bool:
        terms = set(subterms(cond))
        vars_ = {t[1] for t in terms if t[0] == "var"}
        mem = any(t[0] in ("field", "deref", "index") for t in terms)
        x = getattr(s, "x", None)
        if isinstance(s, (Assign, Load, Prim, Cast, AddrOf, PtrArith, Call, Opaque, TableRead)) and x is not None \
                and x in vars_:
            return True
        if isinstance(s, Store):
            if s.step in ("->", "."):
                return any(t[0] == "field" and t[2] == s.field for t in terms)
            return any(t[0] in ("deref", "index") for t in terms)
        if isinstance(s, (Call, Free)) or (isinstance(s, Opaque) and s.x is None):
            return mem
        return False

    # -- statements: the flows they make
    def statement(self, fc: FnCheck, s, conds, dirty):
        lf = fc.lf
        if isinstance(s, Assign) and id(s) in fc.dead:
            return                                     # a constant no path reads: constrains nothing
        named = lambda x: x is not None and x not in lf.temps
        if isinstance(s, (Assign, Load, Prim, Cast, AddrOf, PtrArith)) and named(s.x):
            src = fc.def_term(s)
            if src is None:
                return
            self.flow_var(fc, s, s.x, src, conds, dirty, f"`{s.text}`")
            return
        if isinstance(s, Call):
            if s.f not in self.spec.order:
                return
            callee = self.spec.funcs[s.f]
            for r in self.spec.requires.get(s.f, []):
                self.vc_requires(fc, s, r, conds, dirty)
            grouped = set()
            for g in self.spec.groups.get(s.f, []):
                grouped |= set(g.members)
                self.flow_group_arg(fc, s, g, conds, dirty)
            for i, (n, _) in enumerate(callee.params):
                if n in grouped or i >= len(s.args):
                    continue
                at = fc.atom(s.args[i])
                if at is None:
                    continue
                dst = fc.callee_param_inst(s, n)
                if dst is None:
                    continue
                self.flow(fc, s, dst, None, at, conds, dirty, f"argument {n} of {s.f}")
            if named(s.x):
                src = fc.def_term(s)
                self.flow_var(fc, s, s.x, src, conds, dirty, f"the result of {s.f}")
            return
        if isinstance(s, Store):
            place = fc.place(s)
            if place is None:
                return
            if s.v is None:
                o = fc.owner(place)
                if o is not None and o[0] is not None and o[0].explicit:
                    self.unsup(fc.f, s.line, s.text, "the stored value is not visible to the types")
                return
            v = fc.atom(s.v)
            if v is None:
                return
            if place[0] in ("index", "deref") and place[1][0] != "addr":
                er = fc.elem_rel(place[1])
                if er is not None:
                    self.vc_elements(fc, s, er, place, v, conds, dirty)
            self.flow_store(fc, s, place, v, conds, dirty)
            return
        if isinstance(s, Return):
            if s.y is None or (fc.f, "ret") not in self.spec.slot_types:
                return
            y = fc.atom(s.y)
            if y is None:
                return
            self.flow_var(fc, s, "<ret>", y, conds, dirty, f"`{s.text.rstrip(';')}`")
            return
        if isinstance(s, Opaque) and named(s.x):
            o = fc.owner(("var", s.x))
            if o is not None and o[0] is not None and o[0].explicit:
                self.unsup(fc.f, s.line, s.text, f"{s.x} gets a value the lowering cannot see ({s.reason})")

    def flow_var(self, fc, s, x, src, conds, dirty, what):
        o = fc.owner(("var", x))
        if o is None or o[0] is None:
            return
        inst, own = o
        if not own:                                     # assigning a group member itself
            self.unsup(fc.f, s.line, s.text, f"assignment to {x}, a member of a parameter group")
            return
        self.flow(fc, s, inst, ("var", x), src, conds, dirty, what)

    def flow_store(self, fc, s, place, v, conds, dirty):
        o = fc.owner(place)
        if place[0] == "field":
            upd = lambda enc: ("field", (place[3], place[2]), enc.t(place[1]), enc.t(v))
        elif place[0] == "deref":
            upd = lambda enc: ("deref", csort(fc.ctype(place)), enc.t(place[1]), enc.t(v))
        else:
            # an array element: bounds are out of scope; its relation is the element's
            return
        if o is None or o[0] is None:
            return
        inst, own = o
        # other relations of the same object that mention the field written (data's relation
        # mentions length): they must still have a Rust value afterwards
        extra = []
        if place[0] == "field":
            for (tag, g), r in self.spec.field_rel.items():
                if tag == place[3] and g != place[2] and any(
                        isinstance(n, RL.Name) and not n.primed and n.id == place[2] for n in RL.nodes(r.ast)):
                    extra.append(("field", place[1], g, tag))
        self.flow(fc, s, inst, upd, v, conds, dirty, f"the store `{s.text}`", own=own, place=place,
                  seeds=extra)

    def flow_group_arg(self, fc, s, g: Group, conds, dirty):
        """A parameter group of the callee: its relation, with the callee's parameters bound to the
        arguments, must hold of the Rust value the caller passes."""
        cbind = fc.call_bind(s)
        if any(m not in cbind or cbind[m][0] == "opaque" for m in g.members):
            self.unsup(fc.f, s.line, s.text, f"an argument of {s.f}'s group ({', '.join(g.members)}) "
                                             "is not visible to the types")
            return
        dst = fc.group_inst(g, cbind=cbind, key=("callgroup", id(s), g.members),
                            rust=lambda enc: enc.rconst(f"{s.f}@{s.line}.{g.rname}", g.desc))
        # the Rust value the caller passes: its own group made of the same arguments, or the value of
        # the place the first argument points to
        src_inst = None
        args = [cbind[m] for m in g.members]
        if all(a[0] == "var" for a in args):
            gs = {fc.spec.member.get((fc.f, a[1])) for a in args}
            if len(gs) == 1 and None not in gs:
                cg = gs.pop()
                if [a[1] for a in args] == list(cg.members):
                    src_inst = fc.group_inst(cg)
        first = args[0]
        if src_inst is None and first[0] == "addr":
            o = fc.owner(first[1])
            if o is not None and o[1]:
                src_inst = o[0]
        self.flow(fc, s, dst, None, None, conds, dirty, f"the group ({', '.join(g.members)}) of {s.f}",
                  src_inst=src_inst, seeds=args)

    def _coerce(self, sd: RDesc, dd: RDesc, r):
        """The Rust value the code passes, by the type layer's coercions: (value, side condition)."""
        if sd.sort == dd.sort:
            return r, z3.BoolVal(True), ""
        if dd.kind == "opt" and dd.inner.sort == sd.sort:
            return dd.ctor(1)(r), z3.BoolVal(True), "Some(..)"
        if sd.kind == "opt" and sd.inner.sort == dd.sort:
            return sd.acc(1, r), sd.is_(1, r), "unwrap"
        return None

    def flow(self, fc: FnCheck, s, dst: Inst, upd, src, conds, dirty, what, own=True, place=None,
             src_inst=None, seeds=()):
        """dst ← src (`upd`: the post-state: ("var", x) or a function of the encoder; None: the
        destination's C names are already bound to the source terms, e.g. a callee's parameters)."""
        if src_inst is None and src is not None:
            o = fc.owner(src)
            if o is not None and o[1] and o[0] is not None:
                src_inst = o[0]
            elif src[0] == "addr":
                o = fc.owner(src[1])
                if o is not None and o[1] and o[0] is not None:
                    src_inst = o[0]
        src_terms = set(subterms(src)) if src is not None else set()
        for a in seeds:
            src_terms |= set(subterms(a))
        involved = [fc.owner(t) for t in src_terms]
        explicit_src = [o[0] for o in involved if o is not None and o[0] is not None and o[0].explicit]
        direct = [fc.owner(t) for t in (set(subterms(src)) if src is not None else set())]
        main = dst.explicit or src is None or \
            any(o is not None and o[0] is not None and o[0].explicit for o in direct)
        if not main and not seeds:
            return                                    # identity on both sides: the type layer's job
        literal = src is not None and src[0] in ("int", "null")
        vc = "VC5" if literal else ("VC2" if (src_inst is not None and own) else "VC3")
        bases = [t[1] for t in src_terms if t[0] in ("field", "deref")]
        if place is not None:
            bases.append(place[1])
        seed = list(src_terms) + ([place] if place is not None else []) + list(fc.terms_of(dst))
        sess = fc.sess

        def build(k, rw=""):
            enc = fc.enc(k, rw)
            lits, insts, seen = fc.facts(enc, seed, conds, dirty, bases)
            if upd is None:
                post = enc
            elif isinstance(upd, tuple):
                post = enc.post(("var", upd[1], enc.t(src)))
            else:
                post = enc.post(upd(enc))
            return enc, post, lits, insts, seen

        enc1, post1, facts1, insts1, seen1 = build(1)
        rels = [dst.rel] + ([src_inst.rel] if src_inst is not None else []) + [o.rel for o in explicit_src]
        dst_text = text_of(place) if place is not None else (text_of(dst.term) if dst.term else what)
        # other explicit relations of the object that mention the place written
        affected = []
        if place is not None:
            for i in insts1.values():
                if i.explicit and i.key != dst.key and i.kind != "inv":
                    ts = set()
                    for x in fc.terms_of(i):
                        ts |= set(subterms(x))
                    if any(t[0] == place[0] and (t[0] != "field" or (t[2], t[3]) == (place[2], place[3]))
                           for t in ts if t[0] in ("field", "deref")):
                        affected.append(i)
        if not main:
            self._check_affected(fc, s, affected, post1, facts1, place, conds)
            return
        self.stat(vc, "checked")
        w = enc1.rconst(f"w{next(self._w)}", dst.desc)
        goal1 = fc.formula(dst, post1, w)
        # 1. a Rust value of a compatible sort flows: entailment (VC2)
        if src_inst is not None and own:
            co = self._coerce(src_inst.desc, dst.desc, src_inst.rust(enc1))
            if co is not None:
                val, side, how = co
                res, m = sess.check(facts1 + [sess.goal(z3.Not(z3.And(side, fc.formula(dst, post1, val))))])
                if res == z3.unsat:
                    self._check_affected(fc, s, affected, post1, facts1, place, conds)
                    if place is not None:
                        self._check_base(fc, s, place, seed, conds, dirty, bases)
                    return
                if res == z3.unknown:
                    self.stat(vc, "unknown")
                    self.unsup(fc.f, s.line, s.text, "solver gave up (entailment)")
                    return
                names = self._ptr_names(m)
                cs = self.render(m, [(enc1, seen1)], names)
                rv = self.rval(m, src_inst.rust(enc1), src_inst.desc, names)
                # the Rust code may still write a constant (y = t->nil  ==>  y = None)
                if self._constant(fc, dst, build, w) and self._realizable(fc, facts1, dst, post1) is True:
                    return
                # a group argument has no single source term: name the arguments instead
                srcs = [src] if src is not None else list(seeds)
                src_text = ", ".join(text_of(t) for t in srcs)
                vals = ", ".join(f"{text_of(t)} = {self._val(m, enc1, t, names)}" for t in srcs)
                self.conflict("VC2", fc.f, s.line, s.text, rels,
                              f"{what}: the Rust value of {src_text} is {rv} under "
                              f"{self._lab(src_inst)}, but {self._lab(dst)} does not accept "
                              f"{'it' if not how else how + ' of it'} for the C "
                              f"value{'s' if len(srcs) > 1 else ''} {vals}"
                              f"{self._why_local(fc, seen1, conds)}", {"C": cs})
                return
        # 2. a constant or a computed value (VC5 / VC3): some Rust value, determined by the Rust values
        res, m = self._realizable(fc, facts1, dst, post1, model=True)
        if res is False:
            cs = self.render(m, [(enc1, seen1)])
            if literal:
                msg = (f"{what}: the constant {text_of(src)} has no Rust value of type "
                       f"{dst.desc.text or dst.desc.kind} under {self._lab(dst)}")
            else:
                msg = (f"after {what}, {dst_text} = {text_of(src) if src else '(the arguments)'} has no "
                       f"Rust value under {self._lab(dst)}{self._why_local(fc, seen1, conds)}"
                       f"{_ptr_index_hint(dst.rel) if dst.rel is not None else ''}")
            self.conflict(vc, fc.f, s.line, s.text, rels, msg, {"C": cs})
            return
        if res is None:
            self.stat(vc, "unknown")
            self.unsup(fc.f, s.line, s.text, "solver gave up (realizability)")
            return
        if not literal:
            enc2, post2, facts2, _, seen2 = build(2)
            w2 = enc2.rconst(f"w{next(self._w)}", dst.desc)
            cap = dst.rel is not None and RL.mentions_cap(dst.rel.ast)
            g = sess.goal(z3.And(goal1, fc.formula(dst, post2, w2), RL.differ(dst.desc, w, w2, cap)))
            res, m = sess.check(facts1 + facts2 + [g])
            if res == z3.sat:
                names = self._ptr_names(m)
                self.conflict(vc, fc.f, s.line, s.text, rels,
                              f"after {what}, the Rust value of {dst_text} is not determined by the Rust "
                              f"values in scope: two C states with the same Rust values need "
                              f"{self.rval(m, w, dst.desc, names)} and {self.rval(m, w2, dst.desc, names)}"
                              f"{self._why_local(fc, seen1, conds)}",
                              {"state 1": self.render(m, [(enc1, seen1)], names),
                               "state 2": self.render(m, [(enc2, seen2)], names)})
                return
            if res == z3.unknown:
                self.stat(vc, "unknown")
                self.unsup(fc.f, s.line, s.text, "solver gave up (determinacy)")
                return
        self._check_affected(fc, s, affected, post1, facts1, place, conds)
        if place is not None:
            self._check_base(fc, s, place, seed, conds, dirty, bases)

    def _why_local(self, fc, terms, conds=()) -> str:
        """Name the path-fact limitation when the VC involves a value an earlier statement wrote but
        no fact in scope describes (written in another block, before a call, or in a loop)."""
        known = set()
        for c, _ in conds:
            known |= set(subterms(c))
        earlier = sorted({text_of(t) for t in terms if self._written(fc, t) and t not in known})
        terms = set(terms)
        for fact, line, call in fc.dropped:
            if any(t in terms for t in subterms(fact) if t[0] in ("field", "deref")) and fact not in known:
                return (f" [the call-invalidation limitation: the fact {text_of(fact)} held before the call "
                        f"to {call} ({self._where(line)}) and is dropped by it, since the callee may write the memory "
                        "it reads (there are no postconditions)]")
        if not earlier:
            return ""
        return (f" [possibly the path-fact limitation: {', '.join(earlier[:3])} "
                f"{'was' if len(earlier) == 1 else 'were'} written earlier where no fact reaches this "
                "statement (a join after an if, a loop, an enclosing block's early return, or a call "
                "in between)]")

    @staticmethod
    def _written(fc, t) -> bool:
        if t[0] == "var":
            return t[1] in fc.written_vars and t[1] not in fc.temps_all
        if t[0] == "field":
            return (t[3], t[2]) in fc.written_fields
        return False

    def _val(self, m, enc, t, names) -> str:
        try:
            v = m.eval(enc.t(t), model_completion=True)
        except Exception:
            return "?"
        return names(v) if v.sort() == PTR else str(v)

    def _where(self, line) -> str:
        src = getattr(self, "source", None)
        loc = source_loc(src, line) if src is not None and getattr(src, "origins", None) else ""
        return loc or f"line {line}"

    def _lab(self, inst: Inst) -> str:
        return f"{inst.rel.label} ({inst.owner})" if inst.rel is not None else inst.owner

    def _realizable(self, fc, facts, dst: Inst, post, model=False):
        """facts ⇒ ∃w. ψ_dst(post, w), quantifier-free (refine_logic.exists_qf).
        True / False (with a model if asked) / None (unknown)."""
        q, side = RL.exists_qf(dst.desc, lambda w: fc.formula(dst, post, w))
        res, m = fc.sess.check(facts + [fc.sess.goal(z3.And(*side, z3.Not(q)))])
        out = True if res == z3.unsat else False if res == z3.sat else None
        return (out, m) if model else out

    def _constant(self, fc, dst, build, w) -> bool:
        """The destination's Rust value is the same in every state (the Rust code writes a literal)."""
        encA, postA, factsA, _, _ = build(1, "")
        encB, postB, factsB, _, _ = build(2, "#b")
        wa = encA.rconst(f"w{next(self._w)}", dst.desc)
        wb = encB.rconst(f"w{next(self._w)}", dst.desc)
        g = fc.sess.goal(z3.And(fc.formula(dst, postA, wa), fc.formula(dst, postB, wb), RL.differ(dst.desc, wa, wb)))
        res, _ = fc.sess.check(factsA + factsB + [g])
        return res == z3.unsat

    def _check_affected(self, fc, s, affected, post1, facts1, place, conds=()):
        for i in affected:
            self.stat("VC3", "checked")
            ok, m = self._realizable(fc, facts1, i, post1, model=True)
            if ok is False:
                self.conflict("VC3", fc.f, s.line, s.text, [i.rel],
                              f"the store `{s.text}` changes {text_of(place)}, which {self._lab(i)} mentions, "
                              f"to a state with no Rust value{self._why_local(fc, set(subterms(place)), conds)}",
                              {"C (before)": self.render(m, [(fc.enc(1), set(subterms(place)) | fc.terms_of(i)
                                                              | set(x for t in fc.terms_of(i) for x in subterms(t)))])})
            elif ok is None:
                self.stat("VC3", "unknown")
                self.unsup(fc.f, s.line, s.text, "solver gave up (realizability of a related field)")

    def _check_base(self, fc, s, place, seed, conds, dirty, bases):
        """The object written through must be a Rust object determined by the Rust values (VC3)."""
        base = place[1]
        if base[0] == "addr":
            return
        explicit = [fc.owner(t) for t in subterms(base)]
        # only pointers whose own Rust value is related by an explicit relation (a link that may be
        # None); a group member (`*length`) is a place of the group's Rust value, not a link
        if not any(o is not None and o[0] is not None and o[0].explicit and o[1] for o in explicit):
            return
        self.stat("VC3", "checked")
        e1, e2 = fc.enc(1), fc.enc(2)
        f1, _, seen1 = fc.facts(e1, seed, conds, dirty, bases)
        f2, _, seen2 = fc.facts(e2, seed, conds, dirty, bases)
        res, m = fc.sess.check(f1 + f2 + [fc.sess.lit(("samebase", base), lambda: e1.t(base) != e2.t(base))])
        if res == z3.sat:
            names = self._ptr_names(m)
            rels = [o[0].rel for o in explicit if o is not None and o[0] is not None and o[0].explicit]
            self.conflict("VC3", fc.f, s.line, s.text, rels,
                          f"`{s.text}` writes through {text_of(base)}, but which object that is cannot be told "
                          f"from the Rust values (it has no Rust reference to write through)",
                          {"state 1": self.render(m, [(e1, seen1)], names),
                           "state 2": self.render(m, [(e2, seen2)], names)})
        elif res == z3.unknown:
            self.stat("VC3", "unknown")
            self.unsup(fc.f, s.line, s.text, "solver gave up (object written)")

    # -- VC7: preconditions hold at every call
    def vc_requires(self, fc, s, r: Relation, conds, dirty):
        try:
            t = fc.pred_term(r.ast, fc.call_bind(s))
        except (RefineError, Unsup) as e:
            self.unsup(fc.f, s.line, s.text, f"{r.owner}: {e} (an argument is not visible to the types)")
            return
        self.stat("VC7", "checked")
        enc = fc.enc(1)
        lits, _, seen = fc.facts(enc, [t], conds, dirty, [])
        res, m = fc.sess.check(lits + [fc.sess.lit(("req", t), lambda: z3.Not(enc.cond(t)))])
        if res == z3.sat:
            self.conflict("VC7", fc.f, s.line, s.text, [r],
                          f"the call may violate {r.label} ({r.owner}: {r.text}): for these arguments it is "
                          f"{text_of(t)}, which the facts here do not establish{self._why_local(fc, seen, conds)}",
                          {"C": self.render(m, [(enc, seen)])})
        elif res == z3.unknown:
            self.stat("VC7", "unknown")
            self.unsup(fc.f, s.line, s.text, "solver gave up (precondition)")

    # -- VC8: every element written satisfies the element invariant
    def vc_elements(self, fc, s, r: Relation, place, v, conds, dirty):
        self.stat("VC8", "checked")
        enc = fc.enc(1)
        lits, _, seen = fc.facts(enc, [v, place], conds, dirty, [place[1]])
        inst = fc.elem_inst(r, v)
        try:
            g = fc.sess.goal(z3.Not(fc.formula(inst, enc)))
        except (RefineError, Unsup) as e:
            self.unsup(fc.f, s.line, s.text, str(e))
            return
        res, m = fc.sess.check(lits + [g])
        if res == z3.sat:
            self.conflict("VC8", fc.f, s.line, s.text, [r],
                          f"`{s.text}` writes {text_of(v)} = {self._val(m, enc, v, self._ptr_names(m))} into "
                          f"{text_of(place[1])}, whose elements must satisfy {r.text} ({r.label})"
                          f"{self._why_local(fc, seen, conds)}", {"C": self.render(m, [(enc, seen)])})
        elif res == z3.unknown:
            self.stat("VC8", "unknown")
            self.unsup(fc.f, s.line, s.text, "solver gave up (element invariant)")

    # -- VC4: conditions must be decidable from the Rust values
    def vc_cond(self, fc: FnCheck, s, c, conds, dirty):
        terms = set(subterms(c))
        involved = [fc.owner(t) for t in terms]
        rels = [o[0].rel for o in involved if o is not None and o[0] is not None and o[0].explicit]
        if not rels:
            return
        try:
            self.stat("VC4", "checked")
            bases = [t[1] for t in terms if t[0] in ("field", "deref")]
            e1, e2 = fc.enc(1), fc.enc(2)
            f1, insts, seen1 = fc.facts(e1, [c], conds, dirty, bases)
            f2, _, seen2 = fc.facts(e2, [c], conds, dirty, bases)
            g = fc.sess.lit(("differs", c), lambda: z3.And(e1.cond(c), z3.Not(e2.cond(c))))
            res, m = fc.sess.check(f1 + f2 + [g])
        except (RefineError, Unsup) as e:
            self.unsup(fc.f, s.line, s.text, str(e))
            return
        if res == z3.sat:
            names = self._ptr_names(m)
            st1 = self.render(m, [(e1, seen1)], names)
            st2 = self.render(m, [(e2, seen2)], names)
            rust = {}
            for i in insts.values():
                if i.rust is not None and i.desc is not None and i.explicit:
                    try:
                        label = (text_of(i.term) if i.term else i.own_name) + "'"
                        rust[label] = self.rval(m, i.rust(e1), i.desc, names)
                    except Exception:
                        pass
            cond_text = s.text.replace("while ", "").replace("if ", "")
            self.conflict("VC4", fc.f, s.line, s.text, rels,
                          f"the condition {cond_text} cannot be decided from the Rust values: two C states with "
                          f"the same Rust values give true and false{self._why_local(fc, seen1, conds)}",
                          {"state 1 (true)": st1, "state 2 (false)": st2, "Rust (both)": rust})
        elif res == z3.unknown:
            self.stat("VC4", "unknown")
            self.unsup(fc.f, s.line, s.text, "solver gave up (observability)")


# ------------------------------------------------------------------ entry points


def check_relations(funcs: dict, doc: dict, prog_structs: dict | None = None,
                    consts: dict | None = None, source=None) -> RefineResult:
    """Check the representation relations of a proposal against the lowered C (`funcs`).
    `prog_structs`: C structs by tag/typedef (default: `funcs.structs`); `consts`: enum constants and
    macros usable in relations ({name: value or (value, ctype)}, e.g. `parse_c(src).enums`)."""
    structs = dict(getattr(funcs, "structs", {}) or {})
    structs.update(prog_structs or {})
    spec = Spec(funcs, doc, structs, consts or {})
    chk = Checker(spec)
    chk.source = source
    chk.unsupported += spec.unsupported
    chk.wellformed()
    if spec.relations:
        for f in (doc.get("functions") or {}):
            lf = funcs.get(f)
            if lf is None or not lf.has_body:
                continue
            chk.function(lf)
    for f, lf in funcs.items():
        if f in (doc.get("functions") or {}) and lf.has_body:
            n_opaque = sum(1 for s in lf.walk() if isinstance(s, Opaque) and s.x is None
                           and any(f"->{fld}" in s.text or f".{fld}" in s.text
                                   for (tag, fld) in spec.field_rel))
            if n_opaque:
                chk.unsup(f, 0, f"{n_opaque} write(s) to memory", "not lowered (nested place such as "
                          "`a->b->c = v`): a relation-bearing field may be written unseen")
    if source is not None and getattr(source, "origins", None):
        for c in chk.conflicts:
            c.loc = source_loc(source, c.line)
    return RefineResult(not chk.conflicts, chk.conflicts, chk.notes + spec.notes, chk.unsupported,
                        [r.ref for r in spec.relations], chk.stats)


def source_loc(source, line: int) -> str:
    """`file:line` of a line of a `Source` (the concatenated project text)."""
    if not 0 < line <= len(source.origins):
        return ""
    f = source.origins[line - 1]
    return f"{Path(f).name}:{sum(1 for o in source.origins[:line] if o == f)}"


def view_len_of(key: str, v) -> tuple | None:
    """(pointer, length) of a two-member group `"(a, n)": {"type": T, "relation": "... v' == a[0..n]
    ..."}`: the type layer can see it as `"a": T, "n": {"len_of": "a"}` (design-sequences.md §2.4).
    None for any other group (it stays with the refinement layer only)."""
    members = group_members(key) or ()
    if len(members) != 2 or not isinstance(v, dict) or not v.get("type") or not v.get("relation"):
        return None
    try:
        vs = RL.views(RL.parse(v["relation"]))
    except RefineError:
        return None
    if len(vs) != 1:
        return None
    x = vs[0]
    if not (isinstance(x.base, RL.Name) and isinstance(x.hi, RL.Name) and isinstance(x.lo, RL.Num)
            and x.lo.value == 0 and {x.base.id, x.hi.id} == set(members) and x.base.id != x.hi.id):
        return None
    return x.base.id, x.hi.id


def _ptr_index_hint(r) -> str:
    """For a relation relating a pointer to its offset in another array (`p' == p - B`, `p == B + p'`):
    why it can fail to be total, and what states it."""
    if not _config().array_pointers:
        return ""
    try:
        pointerish = any(isinstance(n, RL.Bin) and n.op in ("-", "+") and isinstance(n.a, RL.Name)
                         and isinstance(n.b, RL.Name) and n.a.primed != n.b.primed or
                         isinstance(n, RL.Bin) and n.op == "-" and isinstance(n.a, RL.Name) and isinstance(n.b, RL.Name)
                         and not n.a.primed and not n.b.primed for n in RL.nodes(r.ast))
    except Exception:
        return ""
    return ("; an offset of one pointer in another array exists only while it points into that array: "
            "state it as an invariant with the C's bounds (\"invariant\": \"p - B >= 0 && p - B <= n\")") \
        if pointerish else ""


def type_layer_doc(doc: dict) -> tuple:
    """(doc for the type layer, notes): slot entries whose relation is in the refinement syntax keep
    only their `type` (today's core.relation_formula cannot parse it and raises; struct field entries
    likewise), struct `relations`
    / `invariant` / `context` and `enums` are left (the type layer ignores them). A (pointer, length)
    group with a slice view becomes the type layer's `len_of` form (`view_len_of`); other parameter
    groups are removed (listed in the notes: the type layer has no general group form)."""
    import copy
    out, notes = copy.deepcopy(doc), []

    def strip(v, where):
        if isinstance(v, dict) and "relation" in v and "type" in v:
            try:
                ast = RL.parse(v["relation"])
            except RefineError:
                return v
            # indexing, slice views (`a[k]`, `v' == a[0..n]`), address-of and casts (`&a[i]`,
            # `(unsigned char) c`) exist only in the refinement logic
            if any(isinstance(n, (RL.App, RL.Path, RL.View, RL.Index)) or isinstance(n, RL.Un)
                   and (n.op == "&" or n.op.startswith("(")) and _config().array_pointers for n in RL.nodes(ast)) or "<=>" in v["relation"] \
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
                    and not v["type"].strip().startswith("(") and _config().array_pointers:
                # a field relation that names other fields of the struct (`idxptr' == idxptr - idxpool`):
                # in the refinement layer every field of the object is in scope, as in "relations"
                try:
                    others = {n.id for n in RL.nodes(RL.parse(v["relation"]))
                              if isinstance(n, RL.Name) and not n.primed and n.id != k}
                except RefineError:
                    others = set()
                if others:
                    notes.append(f"struct {key}.{k}: relation names other fields; left to the refinement layer")
                    v = v["type"]
            fields[k] = v
    return out, notes


def check_project(path, doc: dict) -> RefineResult:
    """Load, parse and lower a project (as the mtypes CLI does) and check `doc`'s relations."""
    from ..cfront import parse_c
    from . import load, lower_source
    src = load(Path(path))
    prog = parse_c(src.text)
    funcs = lower_source(src)
    consts = dict(prog.enums)
    consts.update({k: v[0] for k, v in prog.consts.items()})
    return check_relations(funcs, doc, None, consts, src)


def main(argv=None) -> int:
    import argparse
    import json
    ap = argparse.ArgumentParser(prog="semadapt.mtypes.refine")
    ap.add_argument("source")
    ap.add_argument("proposal")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    doc = json.loads(Path(a.proposal).read_text())
    res = check_project(a.source, doc)
    print(json.dumps(res.to_json(), indent=1) if a.json else res.text())
    return 0 if res.ok else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())

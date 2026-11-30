"""Steps 2–3: a proposal (Σ, Γ) and the typing rules of the note (§2) that turn every lowered body
into hard and soft subtyping constraints.

Proposal JSON (one entry per function; a type is a Rust type string, or
{"type": ..., "relation": ...} for a non-identity relation):

    {"functions": {
       "next":  {"params": {"pos": "usize"}, "ret": "usize", "locals": {"k": "usize"}},
       "norm1": {"signature": {"type": "(x: i32, y: i32)", "relation": "p.x == x && p.y == y"},
                 "ret": "i32", "locals": {"p": "(i32, i32)" ...}}}}

`params` makes f positional (one type per C parameter, in any order); `signature` makes it
non-positional (one type over the whole parameter tuple; C parameters that are relevant then need
their own types under `locals`, rule Fun). A parameter entry {"len_of": "a"} says the C parameter
is the length of the slice parameter `a` and has no Rust parameter of its own (C's (pointer,
length) pair becomes one `&[T]`); inside the body it is a `usize`.

C structs are mapped once, program-wide (docs/mtypes_notes/design-pointers.md):

    "structs": {"node": {"rust": "Node", "fields": {"key": "i32", "left": "Option<Box<Node>>"}}}
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from ..cfront import arith_conv
from ..types import C_INT, CFloat, CFunPtr, CInt, CPtr, CStruct, CVoid
from .core import (_RINTS, TK, MigType, MTypeError, RComp, T, c_bits, ceil, default_rust,
                   make, mutable, nominals, nullable, parse_rtype, pointer_bits, rint_bits, rust_struct_name,
                   same_struct, value_set, value_set_within)
from . import lifetimes
from .config import current as _config
from .generics import declared as generic_params
from .generics import instance_binding, malformed, mentions, substitute, type_params, unify
from .lower import (AddrOf, Assign, Call, Cast, Free, FunRef, ICall, If, LFunction, Lit, Load, Null, Opaque,
                    Prim, PtrArith, Return, Store, Str, StructLit, TableRead, Var, While, dead_constant_stores,
                    relevant_vars)


# ------------------------------------------------------------------ type references


class SK(StrEnum):
    """The kind of a slot (`Slot.kind`)."""
    PARAM = "param"     # a positional parameter
    SIG = "sig"         # a non-positional parameter tuple
    RET = "ret"
    LOCAL = "local"
    FIELD = "field"     # a struct field (`func` is the struct's tag)


@dataclass(frozen=True)
class Slot:
    """A proposed type: kind is an `SK`."""
    func: str
    kind: SK
    name: str = ""

    def __post_init__(self):
        object.__setattr__(self, "kind", SK(self.kind))

    @property
    def label(self) -> str:
        if self.kind == SK.FIELD:
            return f"field {self.name} of struct {self.func}"
        if self.kind == SK.PARAM:
            return f"Γ({self.name}) in {self.func} (parameter)"
        if self.kind == SK.SIG:
            return f"τin({self.func})"
        if self.kind == SK.RET:
            return f"τout({self.func})"
        return f"Γ({self.name}) in {self.func}"


@dataclass(frozen=True)
class Derived:
    """The type of a temporary, computed from its definition (never proposed)."""
    func: str
    name: str
    text: str            # the C expression it holds

    @property
    def label(self) -> str:
        return f"Γ({self.name}) in {self.func} (derived: {self.text})"


@dataclass(frozen=True)
class LitRef:
    value: int
    ctype: CInt

    @property
    def label(self) -> str:
        return f"literal {self.value}"


@dataclass(frozen=True)
class Proj:
    """A part of a value of structural type: the elements / referent / Some value of `root` at
    tree path `path` (sharing the root's leaves in the SMT encoding)."""
    root: object          # Slot | Derived
    path: tuple
    mt: MigType
    what: str             # "elements of a"

    @property
    def label(self) -> str:
        return f"the {self.what}"


@dataclass(frozen=True)
class Addr:
    """`&x`: a mutable reference to x's value (same leaves as x)."""
    inner: object
    mt: MigType

    @property
    def label(self) -> str:
        return f"&({self.inner.label})"


@dataclass(frozen=True)
class ElemAddr:
    """`&a[i]`: in C both a pointer to one element and the rest of the array; which one the Rust
    code means is decided where it is used (a `&T` parameter: the element; `&[T]`: a sub-slice)."""
    elem: object          # Addr of the element projection (or None)
    sub: object           # the array's own reference (a sub-slice has its type)
    offset: "int | None" = None   # a constant index: the sub-array's length is known

    @property
    def label(self) -> str:
        return f"&(element of {getattr(self.sub, 'label', '?')})"


@dataclass(frozen=True)
class NullRef:
    @property
    def label(self) -> str:
        return "NULL"


def root_of(r):
    while isinstance(r, (Proj, Addr, ElemAddr)):
        r = r.root if isinstance(r, Proj) else r.inner if isinstance(r, Addr) else r.sub
    return r


def _resolve(r, want: "MigType | None", pr=None, g=None):
    """An ElemAddr used where `want` is expected: a sub-slice if `want` is a slice / array / Vec
    reference, else the element's reference. A sub-slice of an array is a slice (`&a[4..]` of a
    `[u8; 8]` is a `&[u8]`, not a `[u8; 8]`)."""
    if not isinstance(r, ElemAddr):
        return r
    t = want.tree if want is not None and want.structural else None
    while t is not None and t.kind == TK.OPT:
        t = t.inner
    if t is not None and (t.kind in (TK.VEC, TK.ARRAY, TK.SLICE) or
                          t.kind in (TK.REF, TK.RAW, TK.BOX) and t.inner.kind in (TK.SLICE, TK.ARRAY, TK.STR)):
        # the callee may take a prefix of what remains after the offset, not more
        want_n = None
        if t is not None:
            a_ = t if t.kind == TK.ARRAY else t.inner if t.kind in (TK.REF, TK.RAW, TK.BOX) and t.inner.kind == TK.ARRAY else None
            want_n = int(a_.name) if a_ is not None and a_.name.isdigit() else None
        return _as_slice(r.sub, pr, g, r.offset, want_n)
    return r.elem if r.elem is not None else r.sub


def _as_slice(r, pr, g, offset=None, want_n=None):
    t = type_of_ref(r, pr, g) if pr is not None else None
    if t is None or not t.structural:
        return r
    tree = t.tree
    arr = tree if tree.kind == TK.ARRAY else tree.inner if tree.kind == TK.REF and tree.inner.kind == TK.ARRAY else None
    if arr is None:
        return r
    mut = True if tree.kind == TK.ARRAY else tree.mut
    if offset is not None and arr.name.isdigit() and want_n is not None and want_n > int(arr.name) - offset:
        # &a[k] of a [T; N] with a constant k leaves N - k elements: the callee wants more
        new = T(TK.REF, T(TK.ARRAY, arr.inner, name=str(max(int(arr.name) - offset, 0))), mut)
    else:
        new = T(TK.REF, T(TK.SLICE, arr.inner), mut)
    root = root_of(r)
    path = r.path if isinstance(r, Proj) else ()
    mt_ = MigType(t.src, ((t.tgt[0][0], RComp(str(new))),), None, str(new))
    if len(mt_.leaves()) != len(t.leaves()):
        return r
    return Proj(root, path, mt_, f"sub-slice of {getattr(r, 'what', getattr(r, 'name', 'it'))}")


@dataclass
class Proposal:
    types: dict                 # Slot -> MigType
    positional: dict            # func -> bool
    param_order: dict           # func -> [C parameter names]
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    struct_rust: dict = field(default_factory=dict)   # C struct key -> Rust struct name
    fixed: set = field(default_factory=set)           # slots of pinned (externally fixed) signatures
    refined: set = field(default_factory=set)         # slots with a relation: flows checked by the refinement layer
    groups: dict = field(default_factory=dict)        # func -> {C param: (group name, Rust type)} (refinement layer)
    unsafe: list = field(default_factory=list)        # slots whose type is not safe Rust (raw pointers, c_void)
    unsafe_free: list = field(default_factory=list)   # those the proposal may change (not pinned)
    field_len: dict = field(default_factory=dict)     # (struct, field) -> the sequence field it is the length of
    struct_lts: dict = field(default_factory=dict)    # C struct tag -> lifetimes its Rust mapping declares
    absorbed: dict = field(default_factory=dict)      # func -> {C param: slice param it is the length of}
    generics: dict = field(default_factory=dict)      # func -> its type parameters ("generics": ["T"])
    struct_generics: dict = field(default_factory=dict)  # C struct tag -> type parameters of its mapping
    size_of: dict = field(default_factory=dict)       # func -> {C param: type parameter it is the size of}
    field_size_of: dict = field(default_factory=dict) # (struct, field) -> type parameter it is the size of

    def sigma_in(self, f: str, i: int) -> Slot | None:
        if not self.positional.get(f):
            return None
        n = self.param_order[f][i]
        if n in self.groups.get(f, {}):
            return None                     # a group member: the refinement layer checks this argument
        return Slot(f, SK.PARAM, n)

    def tau_out(self, f: str) -> Slot | None:
        s = Slot(f, SK.RET)
        return s if s in self.types else None


def _identity_relation(src: tuple, rel) -> bool:
    """`x' == x` (either way round, any spacing / parentheses) for a single C value x."""
    if not isinstance(rel, str) or len(src) != 1:
        return False
    n = src[0][0]
    t = rel.replace(" ", "").strip("()")
    return t in (f"{n}'=={n}", f"{n}=={n}'") or (n == "ret" and t in ("result'==result", "result==result'"))


def _entry(src: tuple, v) -> MigType:
    if isinstance(v, str):
        return make(src, v)
    if isinstance(v, dict) and "type" in v:
        rel = v.get("relation")
        return make(src, v["type"], None if _identity_relation(src, rel) else rel)
    raise MTypeError(f"bad type entry {v!r}: a Rust type or {{\"type\": ..., \"relation\": ...}}")


def parse_proposal(doc: dict, funcs: dict, refined: set | None = None, groups: dict | None = None) -> Proposal:
    """`funcs`: name -> LFunction. Every relevant slot of every function in the proposal must be
    typed; missing or unknown names are reported as errors."""
    pr = Proposal({}, {}, {})
    pr.refined = set(refined or ())
    pr.groups = dict(groups or {})
    structs = getattr(funcs, "structs", {})
    for key, entry in doc.get("structs", {}).items():
        st = structs.get(key)
        if not isinstance(st, CStruct):
            pr.errors.append(f"structs: {key} is not a C struct of the program")
            continue
        pr.struct_rust[st.name] = rust_struct_name(entry.get("rust", key))
        pr.struct_lts[st.name] = lifetimes.declared(entry.get("rust", key))
        for fname, v in entry.get("fields", {}).items():
            try:
                ft = st.field(fname)
            except KeyError:
                pr.errors.append(f"structs: struct {key} has no field {fname}")
                continue
            if isinstance(v, dict) and "len_of" in v:
                # the field is the length of a sequence field (`n_words` of `words: Vec<u32>`): it has
                # no Rust field of its own; inside C it is a usize
                pr.field_len[(st.name, fname)] = v["len_of"]
                v = "usize"
            elif isinstance(v, dict) and "size_of" in v and _config().generics:
                # the element size of the struct's type parameter (a generic queue's `width`)
                pr.field_size_of[(st.name, fname)] = str(v["size_of"])
                v = "usize"
            try:
                pr.types[Slot(st.name, SK.FIELD, fname)] = _entry(((fname, ft),), v)
            except MTypeError as e:
                pr.errors.append(f"structs: {key}.{fname}: {e}")
            if entry.get("pinned"):
                pr.fixed.add(Slot(st.name, SK.FIELD, fname))
    # a struct's type parameters: listed ("generics": ["T"]), or the arguments of its Rust name that
    # are not a known type (`CbmtQueue<'a, T>`)
    known = {rust_struct_name(r).split("<")[0].strip() for r in pr.struct_rust.values()}
    for key, entry in doc.get("structs", {}).items():
        st = structs.get(key)
        if isinstance(st, CStruct) and _config().generics:
            tps = type_params(entry.get("generics")) or generic_params(pr.struct_rust[st.name], known)
            if tps:
                pr.struct_generics[st.name] = tps
    for f, entry in doc.get("functions", {}).items():
        if f not in funcs:
            pr.errors.append(f"{f}: not a lowered function of the program")
            continue
        lf = funcs[f]
        pr.param_order[f] = [n for n, _ in lf.params]
        ptypes = dict(lf.params)
        if entry.get("generics") and _config().generics:
            tps = type_params(entry["generics"])
            bad = malformed(entry["generics"])
            if bad:
                pr.errors.append(f"{f}: generics {bad}: a type parameter is an identifier starting upper case "
                                 f"(T, Elem, `T: Copy`), a lifetime is 'a")
            clash = [n for n in tps if n in {rust_struct_name(r).split("<")[0] for r in pr.struct_rust.values()}]
            if clash:
                pr.errors.append(f"{f}: generics {clash}: the name of a migrated struct, not a type parameter")
            pr.generics[f] = tuple(n for n in tps if n not in clash)

        def put(slot, src, v):
            try:
                pr.types[slot] = _entry(src, v)
            except MTypeError as e:
                pr.errors.append(f"{f}: {slot.label}: {e}")

        if "signature" in entry:
            pr.positional[f] = False
            put(Slot(f, SK.SIG), tuple(lf.params), entry["signature"])
            sig = pr.types.get(Slot(f, SK.SIG))
            for n, c in (sig.tgt if sig is not None else ()):
                if _sequence(parse_rtype(c.text)):
                    # nothing would check it: a component of a signature is opaque, and calls are
                    # not checked (rule Call') (docs/mtypes_notes/design-sequences.md §2.5)
                    _wf(pr).append(f"{f}: τin({f}): {c.text} in a \"signature\" is not checked; a "
                                     f"(pointer, length) pair is a parameter with {{\"len_of\": ...}}, or a "
                                     f"group \"(a, n)\": {{\"type\": \"{c.text}\", \"relation\": \"v' == a[0..n]\"}}")
        else:
            pr.positional[f] = True
            params = entry.get("params", {})
            for n, t in lf.params:
                if n in pr.groups.get(f, {}):
                    continue                 # part of a group: one Rust value, checked by the refinement layer
                if n not in params:
                    pr.errors.append(f"{f}: no type for parameter {n} (a positional signature types every parameter)")
                    continue
                v = params[n]
                if isinstance(v, dict) and "len_of" in v:
                    if v["len_of"] not in ptypes or isinstance(params.get(v["len_of"]), dict) and "len_of" in params[v["len_of"]]:
                        _wf(pr).append(f"{f}: {n} is the length of {v['len_of']!r}, which is not a slice parameter of {f}")
                        continue
                    pr.absorbed.setdefault(f, {})[n] = v["len_of"]
                    v = "usize"
                elif isinstance(v, dict) and "size_of" in v and _config().generics:
                    # the element size of a type parameter (C's `size_t width` beside a `void *`): Rust
                    # knows `size_of::<T>()`, so it has no parameter of its own; inside C it is a usize
                    if v["size_of"] not in pr.generics.get(f, ()):
                        pr.errors.append(f"{f}: {n} is the size of {v['size_of']!r}, which is not a type "
                                         f"parameter of {f} (declare it in \"generics\")")
                        continue
                    pr.size_of.setdefault(f, {})[n] = v["size_of"]
                    v = "usize"
                put(Slot(f, SK.PARAM, n), ((n, t),), v)
            for n in params:
                if n not in ptypes:
                    pr.errors.append(f"{f}: {n} is not a parameter of {f}")
        if entry.get("pinned"):
            # a fixed signature; "pinned": "all" also fixes the locals (a repair round keeps the
            # functions no conflict names exactly as they were)
            pr.fixed |= {Slot(f, SK.PARAM, n) for n, _ in lf.params} | {Slot(f, SK.RET), Slot(f, SK.SIG)}
            if entry["pinned"] == "all":
                pr.fixed |= {Slot(f, SK.LOCAL, n) for n in entry.get("locals", {})}
        if isinstance(lf.ret, CVoid):
            if entry.get("ret") not in (None, "()"):
                pr.errors.append(f"{f}: returns void, but a result type was proposed")
        elif "ret" not in entry:
            pr.errors.append(f"{f}: no result type")
        else:
            put(Slot(f, SK.RET), (("ret", lf.ret),), entry["ret"])
        locals_ = entry.get("locals", {})
        needed = set(lf.relevant)
        if not pr.positional[f]:
            needed |= {n for n in ptypes if n in _relevant_params(lf)}
        for n in sorted(needed):
            if n not in locals_:
                pr.errors.append(f"{f}: no type for relevant variable {n}")
        for n, v in locals_.items():
            if n not in lf.ctypes or n in lf.temps:
                pr.errors.append(f"{f}: {n} is not a variable of {f}")
                continue
            if n in ptypes and pr.positional[f]:
                pr.errors.append(f"{f}: {n} is a parameter; its type comes from `params` (rule Fun)")
                continue
            if n not in needed:
                pr.warnings.append(f"{f}: {n} is not relevant (never reaches a return or a call argument); its type is ignored")
                continue
            put(Slot(f, SK.LOCAL, n), ((n, lf.ctypes[n]),), v)
    for f, absorbed in pr.absorbed.items():
        for n, a in absorbed.items():
            t = pr.types.get(Slot(f, SK.PARAM, a))
            # a nullable buffer `Option<&mut [T]>` is a slice too: C's (NULL, n) is None
            seq = t.tree.inner if t is not None and t.structural and t.tree.kind == TK.OPT else \
                (t.tree if t is not None and t.structural else None)
            if t is not None and not (seq is not None and seq.kind in (TK.REF, TK.VEC) and
                                      (seq.kind == TK.VEC or seq.inner.kind in (TK.SLICE, TK.STR))):
                _wf(pr).append(f"{f}: {n} is the length of {a}, but {a} is {t.tgt_text}, not a slice")
    for slot, t in pr.types.items():
        # floats inside a structured type (`&[f32]` for a `double *`) are compared by name on flows,
        # so their fit to the C data is checked here
        if t.structural:
            for path, named, ctype in nominals(t.tree, t.src[0][1]):
                comp = RComp(named.name)
                if comp.float and isinstance(ctype, (CInt, CFloat)):
                    full = value_set(ctype, RComp("f64" if isinstance(ctype, CFloat) and ctype.bits > 32 else "f32")) \
                        if isinstance(ctype, CFloat) else ("int", c_bits(ctype), ctype.signed)
                    if not value_set_within(full, value_set(ctype, comp)):
                        _wf(pr).append(f"{slot.label}: {t.tgt_text}: the C {ctype} values do not all fit "
                                         f"{named.name} (precision is lost)")
        if t.structural and t.tree.kind == TK.OPT and not isinstance(t.src[0][1], (CPtr, CFunPtr)) \
                and slot not in (refined or set()):
            _wf(pr).append(f"{slot.label}: {t.tgt_text} for a C {t.src[0][1]}: Option is a pointer's "
                             f"nullability; for an integer, say which value is None with a relation")
        if isinstance(t.src[0][1], CFunPtr) and len(t.src) == 1 and len(t.tgt) == 1 and t.identity and _config().icall:
            ft = t.tree if t.structural else T(TK.SCALAR, name=t.tgt[0][1].text)
            ft = ft.inner if ft.kind == TK.OPT else ft
            why = _fn_mismatch(t.src[0][1], ft)
            if why:
                pr.errors.append(f"{slot.label}: {t.tgt_text} for the C function pointer {t.src[0][1]}: {why}")
            elif ft.kind == TK.OTHER:
                pr.warnings.append(f"{slot.label}: {t.tgt_text} is not a fn pointer type; its parameters are not checked")
        if t.structural and _unsafe(t.tree, t.tgt_text):
            pr.unsafe.append(f"{slot.label}: {t.tgt_text}")
            if slot not in pr.fixed:
                pr.unsafe_free.append(f"{slot.label}: {t.tgt_text}")
    # a Rust struct name at a C struct position must agree with that struct's mapping
    for slot, t in pr.types.items():
        if not t.structural:
            continue
        for path, named, ctype in nominals(t.tree, t.src[0][1]):
            if isinstance(ctype, CStruct) and ctype.name in pr.struct_rust and not same_struct(pr.struct_rust[ctype.name], named.name):
                _wf(pr).append(f"{slot.label}: {t.tgt_text} names {named.name} where C has struct "
                                 f"{ctype.name}, which is migrated as {pr.struct_rust[ctype.name]}")
    return pr


def _wf(pr) -> list:
    """Where a well-formedness error on a type that parses goes: the errors (condition `wf`, the
    default), or the warnings (the draft solves such a proposal)."""
    return pr.errors if _config().wf else pr.warnings


def _signature_types(f: str, lf, pr) -> list:
    """[(Rust parameter name, type text)] of f's proposed positional signature (a group is one
    parameter; a `len_of` length has none)."""
    out, seen = [], set()
    for n, _ in lf.params:
        if n in pr.absorbed.get(f, {}):
            continue
        if n in pr.groups.get(f, {}):
            gname, gtype = pr.groups[f][n]
            if gname not in seen:
                seen.add(gname)
                out.append((gname, gtype))
            continue
        t = pr.types.get(Slot(f, SK.PARAM, n))
        if t is not None and len(t.tgt) == 1:
            out.append((n, t.tgt_text))
    return out


def _borrow_source(f, y, r, via, sig, pr, struct_lts, nm) -> tuple:
    """Rule Return, for a result that borrows: the C value returned must come from the parameter
    whose lifetime the result carries. (message or None, the parameter's slot)."""
    out_t = pr.types.get(Slot(f, SK.RET))
    if out_t is None or len(out_t.tgt) != 1:
        return None, None
    outs = lifetimes.positions(out_t.tgt_text, struct_lts)
    if not outs or out_t.tree is not None and out_t.tree.kind in (TK.RAW,):
        return None, None
    # where the returned pointer comes from: a parameter itself (or its alias / offset / element), or
    # a value loaded through one (`return n->next` borrows from what n points to)
    root = root_of(r) if r is not None else None
    src = root.name if isinstance(root, Slot) and root.kind == SK.PARAM and root.func == f else None
    if src is None:
        for rt, _, _, _ in via.get(y.name, []):
            if isinstance(rt, Slot) and rt.kind == SK.PARAM and rt.func == f:
                src = rt.name
                break
    if src is None or src in pr.absorbed.get(f, {}):
        return None, None                        # not from a parameter (a global, a literal, an allocation)
    types = dict(sig)
    if src not in types:
        return None, None
    src_slot = Slot(f, SK.PARAM, src)
    srcs = lifetimes.positions(types[src], struct_lts)
    st = pr.types.get(src_slot)
    if not srcs:
        if st is not None and st.structural and st.tree.kind == TK.RAW:
            return None, None                    # a raw pointer: lifetimes are not tracked through it
        return (f"`return {nm(y)}` returns a borrow of {src}, but {src} is {types[src]}, passed by value: the "
                f"borrow would outlive the call (return an owned value, or take {src} by reference)"), src_slot
    lt = outs[0].name
    if lt is None:
        chosen = lifetimes.elided_source(sig, out_t.tgt_text, struct_lts)
        if chosen is not None and chosen != src:
            return (f"`return {nm(y)}` returns a borrow of {src}, but the result {out_t.tgt_text} elides its "
                    f"lifetime, which Rust takes from {chosen}: name it, fn {f}<'a>(.. {src}: &'a ..) -> "
                    f"{out_t.tgt_text.replace('&', chr(38) + chr(39) + 'a ', 1)}"), src_slot
        return None, None
    if lt != "'static" and lt not in {p.name for p in srcs}:
        return (f"`return {nm(y)}` returns a borrow of {src}, but the result's lifetime {lt} is not {src}'s "
                f"({types[src]}): give {src} the lifetime {lt}"), src_slot
    if lt == "'static":
        return (f"`return {nm(y)}` returns a borrow of {src} as {out_t.tgt_text}, but {src} ({types[src]}) "
                f"does not live for 'static"), src_slot
    return None, None


def _rust_size(text: str) -> int | None:
    """size_of::<T>() in bytes for a scalar Rust type (None for others: their size is not checked)."""
    text = text.strip()
    if text in _RINTS or text in ("usize", "isize"):
        return rint_bits(text) // 8
    return {"bool": 1, "char": 4, "f32": 4, "f64": 8}.get(text)


def _fun_value(name: str, f: str, pr, funcs, g):
    """A project function used as a value in f: a Derived reference whose type is the function's
    proposed signature as a fn type (`fn(i32, i32) -> i32`), so the Copy / Call rules compare it with
    the slot it flows into. None if the function has no positional proposal with plain types."""
    lf = funcs.get(name)
    if lf is None or not pr.positional.get(name) or pr.absorbed.get(name) or pr.groups.get(name) or not _config().icall:
        return None
    params = []
    for n, _ in lf.params:
        t = pr.types.get(Slot(name, SK.PARAM, n))
        if t is None or not t.identity or len(t.tgt) != 1:
            return None
        params.append(t.tgt_text)
    ret = ""
    if not isinstance(lf.ret, CVoid):
        t = pr.types.get(Slot(name, SK.RET))
        if t is None or not t.identity or len(t.tgt) != 1:
            return None
        ret = "" if t.tgt_text == "()" else f" -> {t.tgt_text}"
    sig = f"fn({', '.join(params)}){ret}"
    d = Derived(f, f"function {name}", name)
    g.derived[d] = MigType(((name, CFunPtr(lf.ret, tuple(t for _, t in lf.params))),),
                           ((name + "'", RComp(sig)),), None, sig)
    return d


def _fn_mismatch(cf: CFunPtr, ft: T) -> str | None:
    """Why the Rust type `ft` cannot be the C function pointer type `cf` (None: it can). A `fn` type
    needs the C parameter count (unless C leaves it unspecified, `f()`), parameters that hold every
    value the C caller passes, and a result the C caller can hold."""
    if ft.kind in (TK.SCALAR, TK.UNIT, TK.TUPLE, TK.STR, TK.STRING, TK.SLICE, TK.ARRAY, TK.VEC):
        return f"a function pointer cannot be a {ft}"
    if ft.kind != TK.FN:
        return None                       # a named alias, a closure (`Box<dyn Fn>`): not checked here
    align = fn_align(cf, ft)
    if align is None:
        return f"C passes {len(cf.params)} argument(s), {ft} takes {len(ft.items)}"
    for ci, ri in align:
        if ri is None:
            continue                      # the length of the slice before it
        why = _value_fit(cf.params[ci], ft.items[ri], into_rust=True)
        if why:
            return f"parameter {ri + 1}: {why}"
    if isinstance(cf.ret, CVoid):
        return None if ft.inner is None or ft.inner.kind == TK.UNIT else f"C expects no result, {ft} returns {ft.inner}"
    if ft.inner is None or ft.inner.kind == TK.UNIT:
        return f"C expects a {cf.ret} result, {ft} returns nothing"
    why = _value_fit(cf.ret, ft.inner, into_rust=False)
    return f"the result: {why}" if why else None


def fn_align(cf: CFunPtr, ft: T) -> list | None:
    """[(C parameter index, Rust parameter index or None)] of a C function pointer and a Rust fn
    type: one for one, except that a Rust slice / str parameter may take the C length after its
    pointer (`(char *, size_t)` is one `&[u8]`, as `len_of` does for ordinary parameters). None if
    they cannot be matched. A C pointer without its parameters (`f()`) matches any Rust fn."""
    if not cf.params:
        return [(i, i) for i in range(len(ft.items))]
    out, ci = [], 0
    for ri, rp in enumerate(ft.items):
        if ci >= len(cf.params):
            return None
        out.append((ci, ri))
        ci += 1
        seq = rp.inner if rp.kind in (TK.REF, TK.OPT) and rp.inner is not None else rp
        seq = seq.inner if seq.kind == TK.REF and seq.inner is not None else seq
        if seq.kind in (TK.SLICE, TK.STR, TK.VEC) and ci < len(cf.params) and isinstance(cf.params[ci], CInt) \
                and len(cf.params) - ci > len(ft.items) - ri - 1:
            out.append((ci, None))
            ci += 1
    return out if ci == len(cf.params) else None


# Rust's C-compatible aliases (core::ffi / libc / std::os::raw) are the scalars they stand for
_C_ALIASES = {"c_char": "i8", "c_schar": "i8", "c_uchar": "u8", "c_short": "i16", "c_ushort": "u16",
              "c_int": "i32", "c_uint": "u32", "c_longlong": "i64", "c_ulonglong": "u64",
              "c_float": "f32", "c_double": "f64", "size_t": "usize", "ssize_t": "isize"}


def _scalar_alias(rt: T) -> T:
    if rt.kind in (TK.NAMED, TK.OTHER):
        n = rt.name.split("::")[-1]
        if n in ("c_long", "c_ulong"):
            return T(TK.SCALAR, name=("i" if n == "c_long" else "u") + str(pointer_bits()))
        if n in _C_ALIASES:
            a = _C_ALIASES[n]
            return T(TK.NAMED, name=a) if a.startswith("f") else T(TK.SCALAR, name=a)
    return rt


def _value_fit(ct, rt: T, into_rust: bool) -> str | None:
    """A C value of type ct and a Rust value of type rt across a function-pointer call: every C value
    has a Rust value (into_rust: a C argument) or every Rust value has a C value (a Rust result)."""
    from .core import c_bounds
    rt = _scalar_alias(rt)
    if isinstance(ct, CInt):
        if rt.kind != TK.SCALAR:
            return f"the C {ct} is a {rt} in Rust (not an integer)"
        if ct.boolean and rt.name == "bool" or (c_bits(ct) == 8 and not ct.boolean and rt.name in ("u8", "i8")):
            return None
        cb, rb = c_bounds(ct), RComp(rt.name).bounds
        if into_rust and not (rb[0] <= cb[0] and cb[1] <= rb[1]):
            return f"{rt} cannot hold every C {ct} (e.g. {cb[0] if cb[0] < rb[0] else cb[1]})"
        if not into_rust and not (cb[0] <= rb[0] and rb[1] <= cb[1]):
            return f"the C {ct} cannot hold every {rt} (e.g. {rb[0] if rb[0] < cb[0] else rb[1]})"
        return None
    if isinstance(ct, CFloat):
        return None if rt.kind == TK.NAMED and rt.name in ("f32", "f64") else f"the C {ct} is a {rt} in Rust"
    if isinstance(ct, (CPtr, CFunPtr)):
        return f"the C pointer {ct} is a {rt} in Rust" if rt.kind in (TK.SCALAR, TK.UNIT, TK.TUPLE) else None
    return None


def _sequence(t: T) -> bool:
    """A slice, Vec, array or string, possibly behind references, Box or Option."""
    while t.kind in (TK.REF, TK.BOX, TK.OPT) and t.inner is not None:
        t = t.inner
    return t.kind in (TK.VEC, TK.SLICE, TK.ARRAY, TK.STR, TK.STRING)


def _unsafe(t: T, text: str = "") -> bool:
    """Whether a Rust type needs unsafe code to use: raw pointers (`*const T`, `*mut T`, NonNull<T>),
    `c_void`, `unsafe fn` pointers, and types of the libc crate (`libc::FILE`: an opaque C object that
    only unsafe extern functions can use)."""
    if "libc::" in text:
        return True
    if t.kind == TK.RAW or (t.kind in (TK.NAMED, TK.OTHER) and "c_void" in t.name):
        return True
    if t.kind == TK.FN and "unsafe" in t.name:
        return True
    return any(_unsafe(x) for x in ((t.inner,) if t.inner is not None else ()) + tuple(t.items))


def _relevant_params(lf: LFunction) -> set:
    return relevant_vars(lf, with_params=True) & {n for n, _ in lf.params}


# ------------------------------------------------------------------ the target's operator typing

_ARITH = {"+", "-", "*", "/", "%"}
_BITS = {"&", "|", "^"}
_CMP = {"<", "<=", ">", ">=", "==", "!="}


def _is_int(c) -> bool:
    return isinstance(c, RComp) and c.scalar and c.text not in ("bool", "char")


def _lit_fits(v, c, ctype=None) -> bool:
    """Whether an unsuffixed literal takes the type of the other operand, as in Rust: an integer
    literal an integer type that holds it, a float literal (`2.0`) a float type; an integer literal
    never becomes a float (`x * 2` with x: f64 does not compile)."""
    if not isinstance(c, RComp):
        return False
    if c.float:
        return isinstance(ctype, CFloat)
    b = c.bounds
    return not isinstance(ctype, CFloat) and _is_int(c) and b[0] <= v <= b[1]


FLEX = RComp("{integer}")   # an unsuffixed literal's type, decided by the context


def tyop(op: str, a, b) -> RComp | None:
    """TyOp(op, T1′, T2′) for Rust: the type of `a op b`, or None if rustc rejects it. An operand
    is an RComp, or a Lit (an unsuffixed literal: it takes the other operand's type if it fits)."""
    if isinstance(a, Lit) and isinstance(b, Lit):
        if op in _CMP | {"&&", "||"}:
            return RComp("bool")
        # C's usual arithmetic conversions decide the type (`180 / 3.14` is a double, not an int)
        fl = [t for t in (a.ctype, b.ctype) if isinstance(t, CFloat)]
        if fl:
            return RComp(default_rust(max(fl, key=lambda t: t.bits)))
        if isinstance(a.ctype, CInt) and isinstance(b.ctype, CInt):
            return RComp(default_rust(arith_conv(a.ctype, b.ctype)))
        return RComp(default_rust(a.ctype))
    if b is None:                                     # unary
        if isinstance(a, Lit):
            # `~(1 << i)`: still an unsuffixed literal, typed by its context like `1 << i`
            return FLEX if op == "~" and not isinstance(a.ctype, CFloat) else RComp(default_rust(a.ctype))
        if op == "-" and isinstance(a, RComp) and (a.float or _is_int(a) and a.bounds[0] < 0):
            return a
        if op == "!":
            # Rust's `!` exists on bool (logical) and on integers (bitwise); C's logical `!` on an
            # integer is reported by _prim_risks
            return a if a is not None and (a.text == "bool" or _is_int(a)) else None
        if op == "~":
            return a if _is_int(a) else None          # Rust's `!x` on integers
        return None
    if op in ("<<", ">>"):
        if isinstance(a, Lit):
            return FLEX if (isinstance(b, Lit) or _is_int(b)) else None
        return a if _is_int(a) and (isinstance(b, Lit) or _is_int(b)) else None
    if isinstance(a, Lit):
        a = b if (b is not None and _lit_fits(a.value, b, a.ctype)) else None
    elif isinstance(b, Lit):
        b = a if (a is not None and _lit_fits(b.value, a, b.ctype)) else None
    if a is None or b is None or a.text != b.text:
        return None
    if a.float:
        # floats: + - * / % and comparisons, both operands of the same float type
        return RComp("bool") if op in _CMP else a if op in _ARITH else None
    if op in _ARITH:
        return a if _is_int(a) else None
    if op in _BITS:
        return a if (_is_int(a) or a.text == "bool") else None
    if op in _CMP:
        return RComp("bool") if a.scalar else None
    if op in ("&&", "||"):
        return a if a.text == "bool" else None
    return None


# ------------------------------------------------------------------ constraints


@dataclass(frozen=True)
class PlaceNote:
    """What `nav` says about a place it walks to: a note for the Rust code, or (`violation`) a soft
    violation (`s[i]` on a `&str`)."""
    text: str
    violation: bool = False


@dataclass
class Constraint:
    label: str            # H1, S1, ...
    hard: bool
    rule: str             # Copy, Call, Call', Prim, Return
    func: str
    stmt: str             # the lowered statement
    text: str             # the C it came from
    line: int
    lhs: object = None    # Slot | Derived | LitRef  (left of <:)
    rhs: object = None    # Slot | Derived
    what: str = ""        # e.g. "argument 1 of next"
    tyop: tuple | None = None   # Prim: (op, operand types, result or None)
    result: MigType | None = None   # Prim: ⌈T′⌉_T
    const: bool | None = None   # Use / Mut / Null: the verdict, decided by the shape of a type
    why: str = ""               # Use / Mut / Note / Index / Nullable: the explanation
    more: tuple = ()            # Lifetime: further slots the verdict depends on (every borrowed parameter)


@dataclass
class Unchecked:
    func: str
    line: int
    text: str
    why: str


@dataclass
class Generated:
    hard: list
    soft: list
    derived: dict          # Derived -> MigType
    unchecked: list
    opaque: list           # [(func, Opaque)]


class _FunctionRules:
    """The typing rules over one function's lowered body (note §2): `walk` visits the statements in
    order and adds their constraints through `_Rules.add`. The fields set in `__init__` are the
    per-function state the rules share."""

    def __init__(self, rules: "_Rules", f: str, lf: LFunction, sig, called: set, struct_lts: dict):
        self.funcs, self.pr, self.g, self.add = rules.funcs, rules.pr, rules.g, rules.add
        self.f, self.lf, self.sig, self.called, self.struct_lts = f, lf, sig, called, struct_lts
        self.gamma: dict = {}               # temporaries -> Slot | Derived | None (aliases and derived types)
        self.dead = dead_constant_stores(lf)  # `x := NULL` no path reads: constrains no type
        self.conv_temps: set = set()        # temporaries holding an implicit `as` conversion
        self.tested = _null_tested(lf) if _config().null_narrow_vars else set()   # variables tested against
        #                                    NULL (their Some value flows; condition null_narrow_vars)
        # flow-sensitive NULL facts on fields (condition null_narrow_fields; ported from the main tree,
        # 2026-11-23): the places `b->f` / `b.f` (b a named variable) known non-NULL at the current
        # statement (a test on the path, or a test that returned when NULL), and the place each
        # temporary was loaded from; a later load of such a place flows as its Some value
        # (`if (dp->id) free_func(dp->id);`)
        self.nonnull: set = set()
        self.loaded: dict = {}
        self.freed = {st.y.name for st in lf.walk() if isinstance(st, Free) and isinstance(st.y, Var)}
        # parameters freed on every path: `free(p)` at the top level of the body with no `return` that
        # can leave before it. Writes through p (or through what was loaded from it) are then not lost
        # to the caller, who cannot read p after the call in C either (`bostree_destroy`)
        self.freed_always = _freed_always(lf)
        # for a value loaded through pointers (`t := p->bytes`): the pointers on the way and whether
        # each allows writes, so a later store through t (`t[i] := v`) needs them all writable
        self.via: dict = {}
        self.defs: dict = {}                # variable -> its latest Prim definition (for conditions)
        self.ranges: dict = {}              # temporary -> a value range tighter than its type (`x >> 4`, `x & 0xF`)
        self.facts: list = []               # enclosing conditions: (Prim, holds), the immediately enclosing ones only
        # temporaries left untyped by an operator Rust does not have (`i64 + u8`): why, and the operand
        # types it depends on; a hard flow out of one is a hard conflict (rule Op), not a skipped check
        self.ill: dict = {}
        self.sized: dict = {}               # temporaries loaded from a size_of field -> its type parameter
        self.binding: dict = {}             # the type-variable binding of the last generic call

    def run(self):
        self.walk(self.lf.body)
        self.external_params()

    def ref(self, a):
        if isinstance(a, Lit) and isinstance(a.ctype, CFloat):
            return None                      # a float constant: any float type holds it (approximately)
        if isinstance(a, Lit):
            return LitRef(a.value, a.ctype)
        if isinstance(a, Null):
            return NullRef()
        if isinstance(a, Str):
            d = Derived(self.f, "string literal", a.text)
            self.g.derived[d] = make((("s", CPtr(CInt(8, True))),), "&str")
            return d
        if isinstance(a, FunRef):
            return _fun_value(a.name, self.f, self.pr, self.funcs, self.g)
        if not isinstance(a, Var):
            return None
        n = a.name
        if n in self.lf.temps:
            r = self.gamma.get(n)
            return None if isinstance(r, Lit) else r     # a shifted literal has no value to check
        if self.pr.positional[self.f] and n in self.pr.param_order[self.f]:
            s = Slot(self.f, SK.PARAM, n)
            # a member of a parameter group has no type here: the refinement layer checks it
            return s if s in self.pr.types else None
        s = Slot(self.f, SK.LOCAL, n)
        return s if s in self.pr.types else None

    def mt(self, r) -> MigType | None:
        return type_of_ref(r, self.pr, self.g)

    def nav(self, r, step, fld="", ctag="", ctype=None, name="", index=None):
        """The place `r[..]` / `*r` / `r->fld`: (reference, [PlaceNote], error, written-through node)."""
        t = self.mt(r)
        if t is None:
            return None, [], None, None
        if not t.structural:
            if t.identity and len(t.tgt) == 1 and t.tgt[0][1].scalar:
                return None, [], f"{name} is {t.tgt_text}, not a pointer, array or struct", None
            return None, [], None, None      # a relation type (e.g. a struct as a tuple): not followed
        root = root_of(r) if not isinstance(r, Addr) else r
        if isinstance(r, Addr):         # *(&x) is x
            if step == "*" or step == "[]":
                return r.inner, [], None, T(TK.REF, mut=True)
        path = r.path if isinstance(r, Proj) else ()
        cur, notes, through = t.tree, [], None
        while cur.kind == TK.OPT:
            notes.append(PlaceNote(f"unwrap: {name} is {t.tgt_text}"))
            cur, path = cur.inner, path + ("?",)
        if step in ("[]", "*"):
            if cur.kind in (TK.REF, TK.BOX, TK.RAW, TK.RC):
                through = cur
                path, cur = path + ({TK.REF: "&", TK.BOX: "box", TK.RAW: "ptr", TK.RC: "box"}[cur.kind],), cur.inner
                while cur.kind == TK.CELL:
                    path, cur = path + ("cell",), cur.inner
                if cur.kind in (TK.VEC, TK.ARRAY, TK.STRING) and isinstance(ctype, CPtr):
                    pass        # `*data` with C `char **data`: the Vec itself, not an element
                elif cur.kind in (TK.SLICE, TK.VEC, TK.ARRAY):
                    if step == "*":
                        notes.append(PlaceNote(f"*{name} is {name}[0]"))
                    path, cur = path + ("[]",), cur.inner
                elif cur.kind == TK.STR:
                    if step == "[]":
                        notes.append(PlaceNote(f"index a str: {name} is {t.tgt_text}, which Rust cannot index "
                                               f"by position (`{name}.as_bytes()[i]`, or make it &[u8])", True))
                    path, cur = path + ("[]",), T(TK.SCALAR, name="u8")
                elif step == "[]" and not (isinstance(index, Lit) and index.value == 0):
                    return None, notes, (f"{name} is {t.tgt_text}, a single value, but `{name}[{index}]` "
                                         f"indexes it: it needs a slice"), None
            elif cur.kind in (TK.SLICE, TK.VEC, TK.ARRAY, TK.STRING):
                through = cur
                if cur.kind == TK.STRING:
                    path, cur = path + ("[]",), T(TK.SCALAR, name="u8")
                else:
                    path, cur = path + ("[]",), cur.inner
            else:
                return None, notes, f"{name} is {t.tgt_text}, which cannot be indexed or dereferenced", None
            part = MigType(((name, ctype),), ((name + "'", RComp(str(cur))),), None, str(cur))
            if isinstance(root, Slot) or isinstance(root, Derived):
                from .core import leaf_label
                return Proj(root, path, part, f"{leaf_label(path)} of {name}"), notes, None, through
            return None, notes, None, through
        # a field
        while cur.kind in (TK.REF, TK.BOX, TK.RAW, TK.OPT, TK.RC, TK.CELL):
            if cur.kind == TK.CELL:
                cur = cur.inner
                continue
            if cur.kind == TK.OPT:
                notes.append(PlaceNote(f"unwrap: {name} is {t.tgt_text}"))
            elif through is None:
                through = cur
            cur = cur.inner
        if cur.kind in (TK.ARRAY, TK.SLICE, TK.VEC) and cur.inner is not None and cur.inner.kind == TK.NAMED:
            # `P->f` with C `T P[1]` (or a pointer into an array): the field of element 0
            if through is None:
                through = cur
            cur = cur.inner
        if cur.kind != TK.NAMED:
            return None, notes, f"{name} is {t.tgt_text}, not a struct (it has no field {fld})", None
        want = self.pr.struct_rust.get(ctag)
        if want is not None and not same_struct(want, cur.name):
            return None, notes, f"{name} is {t.tgt_text}, but struct {ctag} is migrated as {want}", None
        slot = Slot(ctag, SK.FIELD, fld)
        if slot not in self.pr.types:
            return None, notes, None, through or cur
        tps = self.pr.struct_generics.get(ctag)
        ft = self.pr.types[slot]
        if tps and want is not None and ft.identity and len(ft.tgt) == 1 and mentions(ft.tgt_text, tps):
            # a field of a generic struct read through an instance (`CbmtQueue<u32>`): its type with the
            # struct's parameters bound to the instance's arguments, owned by the struct
            binding = instance_binding(want, cur.name, tps)
            if binding:
                d = Derived(ctag, f"field {fld} of {cur.name}", f"field {fld} of {cur.name}")
                if d not in self.g.derived:
                    try:
                        self.g.derived[d] = make(ft.src, substitute(ft.tgt_text, binding))
                    except MTypeError:
                        return slot, notes, None, through or cur
                return d, notes, None, through or cur
        return slot, notes, None, through or cur

    def note(self, msg, **base):
        self.add(Constraint("", False, "Note", why=msg, **base))

    def nm(self, v) -> str:
        """A variable as the C expression it holds (temporaries are internal)."""
        return self.lf.texts.get(str(v), str(v))

    def flow(self, a, **base):
        """The type of `a` as a value flowing somewhere: a variable the function tests against
        NULL is used, in Rust, under `if let Some(..)`: its Some value flows (note 07)."""
        r = self.ref(a)
        t = self.mt(r)
        if (isinstance(a, Var) and a.name in self.tested and t is not None and t.structural
                and t.tree.kind == TK.RAW and t.tree.name != "NonNull"
                and isinstance(root_of(r), (Slot, Derived)) and not isinstance(r, Addr)):
            # a raw pointer tested against NULL flows as a non-null one (same leaves)
            nn = T(TK.RAW, t.tree.inner, t.tree.mut, name="NonNull")
            path = r.path if isinstance(r, Proj) else ()
            part = MigType(t.src, ((t.tgt[0][0], RComp(str(nn))),), None, str(nn))
            if base:
                self.note(f"{a} is tested against NULL: non-null here", **base)
            return Proj(root_of(r), path, part, f"non-null {a}")
        if (isinstance(a, Var) and a.name in self.tested and t is not None and t.structural
                and t.tree.kind == TK.OPT and isinstance(root_of(r), (Slot, Derived))
                and not isinstance(r, Addr)):
            inner = t.tree.inner
            path = (r.path if isinstance(r, Proj) else ()) + ("?",)
            part = MigType(t.src, ((t.tgt[0][0], RComp(str(inner))),), None, str(inner))
            if base:
                self.note(f"{a} is tested against NULL: `if let Some({a}) = …`", **base)
            return Proj(root_of(r), path, part, f"Some value of {a}")
        place = self.loaded.get(a.name) if isinstance(a, Var) else None
        if (place is not None and place in self.nonnull and t is not None and t.structural
                and t.tree.kind == TK.OPT and isinstance(root_of(r), (Slot, Derived))
                and not isinstance(r, Addr)):
            inner = t.tree.inner
            path = (r.path if isinstance(r, Proj) else ()) + ("?",)
            part = MigType(t.src, ((t.tgt[0][0], RComp(str(inner))),), None, str(inner))
            text = f"{place[0]}{place[1]}{place[2]}"
            if base:
                self.note(f"{text} is non-NULL here (tested on this path): `if let Some(..) = {text}`", **base)
            return Proj(root_of(r), path, part, f"Some value of {text}")
        return r

    # ---------------------------------------------------------------- flow-sensitive NULL facts

    def _place(self, a):
        """The field place a temporary was loaded from, as (base, step, field), or None."""
        return self.loaded.get(a.name) if isinstance(a, Var) else None

    def _cond_places(self, cond) -> tuple:
        """(places non-NULL when `cond` holds, places non-NULL when it does not); none when the
        condition null_narrow_fields is off."""
        if not isinstance(cond, Var) or not _config().null_narrow_fields:
            return set(), set()
        k = self._place(cond)
        if k is not None and isinstance(self.lf.ctypes.get(cond.name), CPtr):
            return {k}, set()                                   # `if (b->f)`
        d = self.defs.get(cond.name)
        if isinstance(d, Prim) and d.op in ("!=", "==") and (isinstance(d.y, Null) or isinstance(d.z, Null)):
            k = self._place(d.z if isinstance(d.y, Null) else d.y)
            if k is not None:
                return ({k}, set()) if d.op == "!=" else (set(), {k})
        if isinstance(d, Prim) and d.op == "!" and d.z is None:
            k = self._place(d.y)
            if k is not None:
                return set(), {k}                               # `if (!b->f) ... else ...`
        return set(), set()

    def _kill(self, s):
        """Forget the facts statement `s` may invalidate: a call, a free or an unseen write may change
        any field; a field store changes that field (of any object: bases may alias); an assignment
        to a variable changes the places based on it."""
        x = getattr(s, "x", None)
        if x is not None and not isinstance(s, Load):
            self.loaded.pop(x, None)          # a temporary given another value (`c ? b->f : NULL`)
        if not self.nonnull:
            return
        if isinstance(s, (Call, ICall, Free)) or (isinstance(s, Opaque) and s.x is None) \
                or (isinstance(s, Store) and s.step not in ("->", ".")):
            self.nonnull.clear()
            return
        if isinstance(s, Store):
            self.nonnull = {k for k in self.nonnull if k[2] != s.field}
        x = getattr(s, "x", None)
        if x is not None and x not in self.lf.temps:
            self.nonnull = {k for k in self.nonnull if k[0] != x}

    def _survivors(self, body) -> set:
        """The current facts that no statement of `body` (a loop body, run any number of times) kills."""
        keep = set(self.nonnull)
        for s in _walk_all(body):
            if not keep:
                break
            saved, self.nonnull = self.nonnull, keep
            self._kill(s)
            keep, self.nonnull = self.nonnull, saved
        return keep

    def floor_of(self, a):
        if isinstance(a, Lit):
            return a
        if isinstance(a, Var) and isinstance(self.gamma.get(a.name), Lit):
            return self.gamma[a.name]               # `1 << i`: still an unsuffixed literal
        if isinstance(a, Var) and isinstance(self.gamma.get(a.name), LitRef):
            r = self.gamma[a.name]
            return Lit(r.value, r.ctype)
        t = self.mt(self.ref(a))
        return t.floor() if t is not None else None

    def element_size(self, a) -> str | None:
        """The type parameter whose size `a` is: a `{"size_of": "T"}` parameter, or a temporary
        loaded from a `{"size_of": "T"}` struct field (a generic queue's `width`)."""
        if not isinstance(a, Var):
            return None
        return self.pr.size_of.get(self.f, {}).get(a.name) or self.sized.get(a.name)

    def element_index(self, off):
        """The index i of an offset `i * width` (or `width * i`) with width an element size, else None."""
        d = self.defs.get(off.name) if isinstance(off, Var) else None
        if d is None or d.op != "*" or d.z is None:
            return None
        if self.element_size(d.z):
            return d.y
        if self.element_size(d.y):
            return d.z
        return None

    def first_element(self, r, a, p, callee: str, i: int, **base):
        """An array passed where the parameter takes one element (`cbmt_node_copy(&node, tree->nodes)`
        with `src: &CbmtNode`): C passes the pointer to its first element, so the argument is
        `&a[0]` (the element, as for `&a[0]`). Anything else is left as it is."""
        at, pt = self.mt(r), self.mt(p)
        if at is None or pt is None or not (at.structural and pt.structural):
            return r
        seq = at.tree
        while seq.kind in (TK.REF, TK.OPT) and seq.inner is not None and seq.kind == TK.REF:
            seq = seq.inner
        one = pt.tree
        if not (seq.kind in (TK.SLICE, TK.VEC, TK.ARRAY) and one.kind == TK.REF and one.inner is not None
                and one.inner.kind not in (TK.SLICE, TK.VEC, TK.ARRAY, TK.STR) and str(one.inner) == str(seq.inner)):
            return r
        target, _, err, _ = self.nav(r, "[]", "", "", None, self.nm(a), Lit(0, C_INT))
        if err is not None or target is None:
            return r
        self.note(f"argument {i + 1} of {callee} ({self.nm(a)}) is its first element: `&{self.nm(a)}[0]`", **base)
        return _addr(target, self.mt(target), self.nm(a))

    def check_size(self, a, tv: str, i: int, s, **base):
        """The argument for a `{"size_of": "T"}` parameter of a generic call: C passes `sizeof(X)`, Rust
        passes nothing, so the constant must be the size of the type T is bound to here; a caller's
        own element size (generic code forwarding it) is that caller's type parameter."""
        bound = self.binding.get(tv)
        if self.element_size(a):
            return
        size = _rust_size(bound) if bound is not None else None
        if isinstance(a, Lit) and size is not None and a.value != size:
            self.add(Constraint("", True, "Use", lhs=self.pr.sigma_in(s.f, i), const=False, why=(
                f"argument {i + 1} is {a.value}, the size of the elements, but {tv} = {bound} here, "
                f"whose size is {size}"), **base))
        elif not (isinstance(a, Lit) and size is not None):
            self.note(f"`{s.text}`: argument {i + 1} ({self.nm(a)}) is taken to be size_of::<{bound or tv}>()", **base)

    def instantiate(self, s, rs: list, **base) -> dict:
        """A call of a generic function (`"generics": ["T"]`): {callee slot: this call's instance}.
        Every type variable is bound by unifying the callee's parameter types with the arguments'
        types (`&mut [T]` with `&mut [u32]`: T = u32), and one that only the result mentions by the
        destination's type; the instances are Derived references owned by the callee (so a core
        still blames its signature). A variable nothing binds stays an opaque type."""
        vs = self.pr.generics.get(s.f)
        self.binding = {}
        if not vs:
            return {}
        params = [self.pr.sigma_in(s.f, i) if i < len(self.pr.param_order[s.f]) else None
                  for i in range(len(s.args))]
        binding: dict = {}
        for p, r in zip(params, rs):
            pt, at = self.pr.types.get(p) if p is not None else None, self.mt(r) if r is not None else None
            if pt is not None and at is not None and pt.identity and len(pt.tgt) == 1 and len(at.tgt) == 1:
                unify(pt.tgt_text, at.tgt_text, vs, binding)
        out = self.pr.tau_out(s.f)
        dst = self.ref(Var(s.x)) if s.x is not None and s.x not in self.lf.temps else None
        ot, dt = self.pr.types.get(out) if out is not None else None, self.mt(dst) if dst is not None else None
        if ot is not None and dt is not None and ot.identity and len(dt.tgt) == 1:
            unify(ot.tgt_text, dt.tgt_text, vs, binding)
        self.binding = binding
        inst = {}
        args = ", ".join(f"{v} = {binding[v]}" for v in vs if v in binding)
        for slot in [p for p in params if p is not None] + ([out] if out is not None else []):
            t = self.pr.types.get(slot)
            if t is None or not t.identity or len(t.tgt) != 1 or not mentions(t.tgt_text, vs):
                continue
            text = substitute(t.tgt_text, binding)
            what = f"{slot.name or 'result'} of {s.f} at {self.f}:{s.line}"
            d = Derived(s.f, what, f"{'parameter ' + slot.name if slot.name else 'the result'} of {s.f}<{args}>")
            try:
                self.g.derived[d] = make(t.src, text)
            except MTypeError:
                continue
            inst[slot] = d
        if binding:
            self.note(f"`{s.text}`: {s.f}<{', '.join(f'{v} = {binding[v]}' for v in vs if v in binding)}>", **base)
        return inst

    def ill_flow(self, a, what, **base):
        """`a` is a temporary without a type because an operator on its way is not Rust (`self.ill`):
        the hard flow of its value (`what`) cannot be checked, so it fails (rule Op), naming the
        operand types (any one of them can change)."""
        if not (isinstance(a, Var) and a.name in self.ill):
            return
        why, roots = self.ill[a.name]
        self.add(Constraint("", True, "Op", lhs=roots[0], rhs=roots[1] if len(roots) > 1 else None,
                            more=tuple(roots[2:]), const=False,
                            why=f"{why}, so {what} has no type to check", **base))

    def c_operands(self, s, fy, fz, base):
        """C typing facts that Rust spells differently, applied to the operands before TyOp; each is a
        lossless local spelling in the Rust code (a note), not a different type:
        a comparison used as a number (`(a > b) - (b > a)`) is `(a > b) as T`, C's int 0 or 1, with T
        the other operand's integer type (else C's result type); an integer literal with a float is
        that float (`hw * 2` is `hw * 2.0`); a negative literal in `& | ^` with an unsigned operand is
        converted by C to that type (`w ^ ~0` is `w ^ !0`)."""
        if fz is None:
            return fy, fz

        def uint(o):
            return isinstance(o, RComp) and _is_int(o) and o.bounds is not None and o.bounds[0] == 0

        out = []
        for f, o in ((fy, fz), (fz, fy)):
            if s.op in _ARITH and isinstance(f, RComp) and f.text == "bool":
                t = o if isinstance(o, RComp) and _is_int(o) else RComp(default_rust(s.ctype))
                self.note(f"`{s.text}`: a comparison used as a number is `(..) as {t.text}` in Rust "
                          f"(in C it is an int, 0 or 1)", **base)
                f = t
            elif (isinstance(f, Lit) and isinstance(f.ctype, CInt) and isinstance(o, RComp) and o.float
                  and abs(f.value) <= 2 ** (24 if o.text == "f32" else 53)):
                self.note(f"`{s.text}`: the literal {f.value} is `{f.value}.0` in Rust (C converts it to "
                          f"{o.text})", **base)
                f = Lit(f.value, CFloat(32 if o.text == "f32" else 64))
            elif s.op in _BITS and isinstance(f, Lit) and isinstance(f.ctype, CInt) and f.value < 0 and uint(o):
                bits = o.bounds[1].bit_length()
                self.note(f"`{s.text}`: C converts {f.value} to {o.text} ({f.value % (1 << bits):#x}): "
                          f"`!{~f.value}` in Rust", **base)
                f = Lit(f.value % (1 << bits), f.ctype)
            out.append(f)
        fy, fz = out
        if s.op not in ("<<", ">>"):
            # lossless widening: an operand whose Rust type holds only values of the other's type is
            # `y as T` in Rust (`pos += idlen` with i64, u8: `idlen as i64`), the same value C computes;
            # operands neither of which holds the other (`i32` with `u32`) are left to TyOp (rule Op)
            def within(a, b):
                if not (isinstance(a, RComp) and isinstance(b, RComp)) or a.text == b.text:
                    return False
                if _is_int(a) and _is_int(b) and a.bounds is not None and b.bounds is not None:
                    return b.bounds[0] <= a.bounds[0] and a.bounds[1] <= b.bounds[1]
                if b.float and (a.float or _is_int(a) and a.bounds is not None):
                    exact = 2 ** (24 if b.text == "f32" else 53)
                    return (a.text == "f32" and b.text == "f64") if a.float else \
                        -exact <= a.bounds[0] and a.bounds[1] <= exact
                return False
            for a, b, name in ((fy, fz, s.y), (fz, fy, s.z)):
                if within(a, b):
                    self.note(f"`{s.text}`: {self.nm(name)} is `as {b.text}` (lossless: {a.text} values fit)", **base)
                    fy, fz = (b, fz) if a is fy else (fy, b)
                    break
                if (_config().conv and isinstance(a, RComp) and isinstance(b, RComp) and b.float and _is_int(a)
                        and isinstance(s.ctype, CFloat)):
                    # C converts an integer operand of a float operation to the float type (usual arithmetic
                    # conversions), rounding to nearest when the integer has more bits than the mantissa;
                    # Rust's `as` rounds the same way: the same value, so an obligation, not a conflict
                    self.note(f"`{s.text}`: {self.nm(name)} is `as {b.text}` (C converts it too; values beyond "
                              f"2^{24 if b.text == 'f32' else 53} round, in C and in Rust alike)", **base)
                    fy, fz = (b, fz) if a is fy else (fy, b)
                    break
        return fy, fz

    def define_temp(self, x, r):
        if x not in self.gamma:
            self.gamma[x] = r
            return True
        return False

    def target_of(self, x):
        return None if x in self.lf.temps and x not in self.gamma else self.ref(Var(x))

    def walk(self, body):
        prev = None
        for s in body:
            if prev is not None:
                self._kill(prev)             # after the previous statement's own flows were checked
            prev = None if isinstance(s, (If, While)) else s
            base = dict(func=self.f, stmt=str(s), text=s.text, line=s.line)
            if isinstance(s, Prim):
                self.defs[s.x] = s
            if isinstance(s, (If, While)) and isinstance(s.cond, Var) and isinstance(self.lf.ctypes.get(s.cond.name), CPtr):
                r = self.ref(s.cond)
                t = self.mt(r)
                if t is not None:
                    ok = t.structural and nullable(t.tree)
                    self.add(Constraint("", False, "Nullable", lhs=r, const=ok, why="" if ok else
                                        f"`{s.text}`: {self.nm(s.cond)} is {t.tgt_text}, never NULL in Rust "
                                        f"(make it an Option, or drop the test)", **base))
            if isinstance(s, (If, While)):
                cond = self.defs.get(s.cond.name) if isinstance(s.cond, Var) else None
                pos, neg = self._cond_places(s.cond)
                before = set(self.nonnull)
                if isinstance(s, While):
                    entry = self._survivors(s.body)      # facts the body (any iteration) keeps
                    self.nonnull = entry | pos
                    self.facts.append((cond, True))
                    self.walk(s.body)
                    self.facts.pop()
                    self.nonnull = entry                 # the loop may run zero times
                    continue
                self.nonnull = before | pos
                self.facts.append((cond, True))
                self.walk(s.then)
                self.facts.pop()
                out_then = None if _exits(s.then) else self.nonnull
                self.nonnull = before | neg
                self.facts.append((cond, False))
                self.walk(s.els)
                self.facts.pop()
                out_els = None if _exits(s.els) else self.nonnull
                # after the if: what holds on every branch that falls through (`if (!b->f) return;`)
                outs = [o for o in (out_then, out_els) if o is not None]
                self.nonnull = set.intersection(*outs) if outs else before
            elif isinstance(s, Assign) and id(s) in self.dead:
                if s.x not in self.lf.temps:
                    self.note(f"rule Null-Live: `{s.text}` is never read: in Rust `let {s.x};`, assigned later", **base)
                continue
            elif isinstance(s, Assign):
                src = self.flow(s.y) if s.x not in self.lf.temps else self.ref(s.y)
                if s.x in self.lf.temps:
                    if src is None and isinstance(s.y, Var) and s.y.name in self.ill:
                        self.ill.setdefault(s.x, self.ill[s.y.name])
                    if self.define_temp(s.x, src):
                        continue
                    if (isinstance(src, LitRef) and src.value == 0 and self.gamma.get(s.x) is not None
                            and _structural(self.gamma[s.x], self.pr, self.g)):
                        src = NullRef()                  # 0 into a pointer-valued temporary
                    if isinstance(src, NullRef) and self.gamma.get(s.x) is not None and not isinstance(self.gamma[s.x], NullRef):
                        # `c ? p + n : NULL`: the temporary is an Option of p's type, a new value —
                        # p itself need not be nullable
                        t0 = self.mt(self.gamma[s.x])
                        if t0 is not None and t0.structural and t0.tree.kind != TK.OPT:
                            d = Derived(self.f, s.x, s.text)
                            self.g.derived[d] = MigType(t0.src, ((t0.tgt[0][0], RComp(f"Option<{t0.tree}>")),),
                                                        None, f"Option<{t0.tree}>")
                            self.gamma[s.x] = d
                            self.note(f"{s.x} is NULL or a pointer: an Option", **base)
                        continue
                    if isinstance(self.gamma[s.x], LitRef) and isinstance(src, (Slot, Derived)):
                        # `c ? 0 : r`: the literal branch takes the other branch's type
                        old_lit, self.gamma[s.x] = self.gamma[s.x], src
                        self.add(Constraint("", True, "Copy", lhs=old_lit, rhs=src,
                                            what=f"the other branch of {s.x}", **base))
                        continue
                dst = self.ref(Var(s.x))
                if dst is not None and src is not None:
                    self.add(Constraint("", True, "Copy", lhs=src, rhs=dst, what=f"the assignment to {s.x}", **base))
                elif dst is not None:
                    self.ill_flow(s.y, f"the value assigned to {s.x}", **base)
            elif isinstance(s, ICall) and not _config().icall:
                self.g.unchecked.append(Unchecked(self.f, s.line, s.text, "call through a function pointer (icall off)"))
                if s.x in self.lf.temps:
                    self.define_temp(s.x, None)
            elif isinstance(s, ICall):
                r = self.ref(s.fp)
                t = self.mt(r)
                ft = t.tree if t is not None and t.structural else None
                if ft is not None and ft.kind == TK.OPT:
                    self.note(f"{self.nm(s.fp)} is {t.tgt_text}: call it under `if let Some(f) = …`", **base)
                    ft = ft.inner
                cf = self.lf.ctypes.get(s.fp.name)
                cf = cf.elem if isinstance(cf, CPtr) else cf
                if ft is None or ft.kind != TK.FN or not isinstance(cf, CFunPtr):
                    why = (f"{self.nm(s.fp)} has no migration type" if t is None else
                           f"{self.nm(s.fp)} is {t.tgt_text}, not a fn type")
                    self.g.unchecked.append(Unchecked(self.f, s.line, s.text, f"call through a function pointer: {why}"))
                    if s.x in self.lf.temps:
                        self.define_temp(s.x, None)
                    continue
                for ci, ri in (fn_align(cf, ft) or []):
                    if ci >= len(s.args):
                        break
                    a = s.args[ci]
                    if ri is None:
                        self.note(f"argument {ci + 1} ({self.nm(a)}) must be the length of argument {ci}: "
                                  f"the call through {self.nm(s.fp)} takes the slice only", **base)
                        continue
                    cp = cf.params[ci] if ci < len(cf.params) else self.lf.ctypes.get(getattr(a, "name", ""))
                    ra = self.flow(a, **base)
                    if ra is None or cp is None:
                        continue
                    d = Derived(self.f, f"parameter {ri + 1} of {self.nm(s.fp)} at line {s.line}", s.text)
                    self.g.derived[d] = MigType(((f"p{ri}", cp),), ((f"p{ri}'", RComp(str(ft.items[ri]))),), None,
                                                str(ft.items[ri]))
                    self.add(Constraint("", True, "Call", lhs=ra, rhs=d,
                                        what=f"argument {ci + 1} of the call through {self.nm(s.fp)}", **base))
                if s.x is None or isinstance(cf.ret, CVoid) or ft.inner is None or ft.inner.kind == TK.UNIT:
                    continue
                d = Derived(self.f, f"result of {self.nm(s.fp)} at line {s.line}", s.text)
                self.g.derived[d] = MigType((("ret", cf.ret),), (("ret'", RComp(str(ft.inner))),), None, str(ft.inner))
                if s.x in self.lf.temps and self.define_temp(s.x, d):
                    continue
                dst = self.ref(Var(s.x))
                if dst is not None:
                    self.add(Constraint("", True, "Call", lhs=d, rhs=dst,
                                        what=f"the result of the call through {self.nm(s.fp)}", **base))
            elif isinstance(s, Call):
                if s.f not in self.pr.positional:
                    self.g.unchecked.append(Unchecked(self.f, s.line, s.text, f"{s.f} has no proposed type"))
                    if s.x in self.lf.temps:
                        self.define_temp(s.x, None)
                    continue
                inst = {}
                if self.pr.positional[s.f] and (_config().len_of or not self.pr.absorbed.get(s.f)):
                    rs = [self.flow(a, **base) for a in s.args]
                    inst = self.instantiate(s, rs, **base)
                    for i, a in enumerate(s.args):
                        p = self.pr.sigma_in(s.f, i) if i < len(self.pr.param_order[s.f]) else None
                        r = rs[i]
                        if p is None:
                            continue
                        tv = self.pr.size_of.get(s.f, {}).get(p.name)
                        if tv is not None:
                            self.check_size(a, tv, i, s, **base)   # size_of::<T>(): no Rust argument
                            continue
                        p = inst.get(p, p)
                        slice_of = self.pr.absorbed.get(s.f, {}).get(p.name)
                        if slice_of is not None:
                            k = self.pr.param_order[s.f].index(slice_of)
                            self.note(f"argument {i + 1} ({a}) must be the length of argument {k + 1} "
                                      f"({s.args[k] if k < len(s.args) else '?'}): {s.f} takes the slice only", **base)
                            continue
                        if r is None and isinstance(a, Var) and a.name in self.ill:
                            self.ill_flow(a, f"argument {i + 1} of {s.f}", **base)
                            continue
                        if r is not None and _config().generics:
                            r = self.first_element(r, a, p, s.f, i, **base)
                        if r is None:
                            if not (isinstance(a, Var) and a.name in self.conv_temps):   # `a as T`: by construction
                                self.g.unchecked.append(Unchecked(self.f, s.line, s.text,
                                                                  f"argument {i + 1} has no migration type"))
                            continue
                        self.add(Constraint("", True, "Call", lhs=r, rhs=p,
                                            what=f"argument {i + 1} of {s.f}", **base))
                elif self.pr.positional[s.f]:
                    self.g.unchecked.append(Unchecked(self.f, s.line, s.text,
                                                      f"{s.f} takes a (pointer, length) pair (len_of off: rule Call')"))
                else:
                    self.g.unchecked.append(Unchecked(self.f, s.line, s.text,
                                                      f"{s.f} is not positional (rule Call'): its arguments are not checked"))
                out = self.pr.tau_out(s.f)
                if s.x is None or out is None:
                    continue
                out = inst.get(out, out)
                if s.x in self.lf.temps and self.define_temp(s.x, out):
                    continue
                dst = self.ref(Var(s.x))
                if dst is not None:
                    self.add(Constraint("", True, "Call" if self.pr.positional[s.f] else "Call'", lhs=out, rhs=dst,
                                        what=f"the result of {s.f}", **base))
            elif isinstance(s, Prim) and s.op == "-" and _is_ptr(s.y, self.lf) and _is_ptr(s.z, self.lf):
                # pointer difference: the number of elements between two pointers into one array, a C
                # ptrdiff_t (in Rust the difference of two indices, or `offset_from`)
                d = Derived(self.f, s.x, s.text)
                self.g.derived[d] = ceil(RComp("isize"), s.ctype, s.x)
                self.note(f"`{s.text}`: a pointer difference (the elements between them)", **base)
                if s.x in self.lf.temps and self.define_temp(s.x, d):
                    continue
                dst = self.ref(Var(s.x))
                if dst is not None:
                    self.add(Constraint("", True, "Copy", lhs=d, rhs=dst, what=f"the difference {s.x}", **base))
            elif isinstance(s, Prim) and (_is_ptr(s.y, self.lf) or _is_ptr(s.z, self.lf)):
                # pointer comparison: `p == NULL` needs p to be nullable in Rust
                other = s.z if isinstance(s.y, Null) else s.y if isinstance(s.z, Null) else None
                if other is not None:
                    r = self.ref(other)
                    t = self.mt(r)
                    if t is not None:
                        ok = t.structural and nullable(t.tree)
                        self.add(Constraint("", False, "Nullable", lhs=r, const=ok, why="" if ok else
                                            f"`{s.text}`: {other} is {t.tgt_text}, never NULL in Rust "
                                            f"(make it an Option, or drop the check)", **base))
                if s.x in self.lf.temps and s.x not in self.gamma:
                    d = Derived(self.f, s.x, s.text)
                    self.g.derived[d] = ceil(RComp("bool"), C_INT, s.x)
                    self.gamma[s.x] = d
            elif isinstance(s, Prim):
                fy, fz = self.floor_of(s.y), (self.floor_of(s.z) if s.z is not None else None)
                if fy is None or (s.z is not None and fz is None):
                    if s.x in self.lf.temps:
                        ill = next((self.ill[a.name] for a in (s.y, s.z) if isinstance(a, Var) and a.name in self.ill), None)
                        if ill is not None and s.op not in _CMP | {"&&", "||"}:
                            self.ill.setdefault(s.x, ill)
                        self.define_temp(s.x, None)
                    continue
                fy, fz = self.c_operands(s, fy, fz, base)
                res = tyop(s.op, fy, fz)
                if res == FLEX:
                    # a literal shifted by a variable takes its type from the context, like the
                    # literal itself; nothing to check here
                    if s.x in self.lf.temps and s.x not in self.gamma:
                        self.gamma[s.x] = Lit(0, s.ctype)
                    continue
                lifted = ceil(res, s.ctype, s.x) if res is not None else None
                vr_ = _value_range(s, self.ranges.get(s.y.name, fy) if isinstance(s.y, Var) else fy, fz) \
                    if _config().value_ranges else None
                if vr_ is not None:
                    self.ranges[s.x] = vr_
                for msg in _float_risks(s, res):
                    self.add(Constraint("", False, "Overflow", const=False, why=msg, **base))
                vr_on = _config().value_ranges          # off: the overflow checks see the types only
                for msg in _prim_risks(s, fy, fz, res, self.lf, self.facts[-1:] if vr_on else (),
                                       self.ranges if vr_on else {}):
                    self.add(Constraint("", False, "Overflow", const=False, why=msg, **base))
                # comparing with a constant the Rust type cannot hold: the test is never (or always) true
                for var, lit, fv in ((s.y, s.z, fy), (s.z, s.y, fz)):
                    if (s.op in ("==", "!=", "<", "<=", ">", ">=") and isinstance(lit, Lit) and isinstance(var, Var)
                            and isinstance(fv, RComp) and _is_int(fv) and fv.bounds is not None
                            and not fv.bounds[0] <= lit.value <= fv.bounds[1] and root_of(self.ref(var)) is not None):
                        self.add(Constraint("", True, "Use", lhs=root_of(self.ref(var)), const=False, why=(
                            f"`{s.text}` compares {self.nm(var)} with {lit.value}, which a {fv.text} cannot hold: "
                            f"the test is decided in Rust but not in C"), **base))
                yc = self.lf.ctypes.get(s.y.name) if isinstance(s.y, Var) else None
                if (s.op in ("<<", ">>") and isinstance(s.z, Lit) and isinstance(yc, CInt) and _is_int(fy)
                        and isinstance(fy, RComp) and fy.bounds is not None
                        and (fy.bounds[1] - fy.bounds[0]).bit_length() <= s.z.value < c_bits(yc)):
                    # `x >> 32` on a u32 does not compile, and x is a 64-bit C value: its type is too narrow
                    self.add(Constraint("", True, "Use", lhs=root_of(self.ref(s.y)), const=False, why=(
                        f"`{s.text}` shifts {self.nm(s.y)} by {s.z.value}, but {self.nm(s.y)} is {fy.text} "
                        f"(C: {yc}): a {fy.text} has only {(fy.bounds[1] - fy.bounds[0]).bit_length()} bits"),
                        **base) if root_of(self.ref(s.y)) is not None else None)
                if s.x in self.lf.temps and s.x not in self.gamma:
                    d = Derived(self.f, s.x, s.text) if lifted is not None else None
                    if d is not None:
                        self.g.derived[d] = lifted
                    else:
                        roots = [r for r in (root_of(self.ref(a)) for a in (s.y, s.z) if a is not None)
                                 if isinstance(r, (Slot, Derived))]
                        ops = ", ".join(str(getattr(t, "text", t)) for t in (fy, fz) if t is not None)
                        if roots and s.op not in _CMP | {"&&", "||"}:    # a test is a bool whatever the fix
                            self.ill[s.x] = (f"`{s.text}` is `{s.op}` on ({ops}), which Rust does not have", roots)
                    self.gamma[s.x] = d
                    self.add(Constraint("", False, "Prim", tyop=(s.op, fy, fz, res), result=lifted,
                                        rhs=None, **base))
                    continue
                self.add(Constraint("", False, "Prim", tyop=(s.op, fy, fz, res), result=lifted,
                                    rhs=self.target_of(s.x), **base))
            elif isinstance(s, Cast) and s.implicit and not _config().conv:
                src = self.ref(s.y) if s.x in self.lf.temps else self.flow(s.y)
                if s.x in self.lf.temps:
                    self.define_temp(s.x, src)
                    continue
                dst = self.ref(Var(s.x))
                if dst is not None and src is not None:
                    self.add(Constraint("", True, "Copy", lhs=src, rhs=dst, what=f"the assignment to {s.x}", **base))
            elif isinstance(s, Cast):
                for msg in _conversion_notes(s, self.lf.ctypes.get(s.y.name) if isinstance(s.y, Var)
                                             else getattr(s.y, "ctype", None), self.nm(s.y)):
                    self.note(msg, **base)
                # x := (T) y: Rust's `as` accepts every integer y, so the result is ⌈T⌉_T
                lifted = ceil(RComp(default_rust(s.ctype)), s.ctype, s.x)
                rule = "Conv" if s.implicit else "Prim"
                tyinfo = ("as", self.floor_of(s.y), None, lifted.floor())
                if s.x in self.lf.temps and s.x not in self.gamma:
                    if s.implicit and isinstance(s.ctype, CInt) and c_bits(s.ctype) == 8 and not s.ctype.boolean:
                        # C's implicit conversion to a C char: char data are bytes, which Rust spells
                        # u8 or i8 (core treats both as the same byte), so the result takes the
                        # destination's spelling (42-Kocaeli: `writechar(arr[i], ..)` with a u8
                        # parameter is `arr[i] as u8`, not an i8); the conversion is the soft
                        # obligation below. Other implicit conversions keep the C destination type
                        # (a C int argument may be negative)
                        self.gamma[s.x] = None
                        self.conv_temps.add(s.x)
                        self.add(Constraint("", False, rule, tyop=tyinfo, result=lifted, **base))
                        continue
                    d = Derived(self.f, s.x, s.text)
                    self.g.derived[d] = lifted
                    self.gamma[s.x] = d
                    if s.implicit:
                        self.add(Constraint("", False, rule, tyop=tyinfo, result=lifted, **base))
                    continue
                self.add(Constraint("", False, rule, tyop=tyinfo, result=lifted, rhs=self.target_of(s.x), **base))
            elif isinstance(s, (Load, Store)) and s.step in ("->", ".") and not _config().fields:
                self.g.opaque.append((self.f, Opaque(getattr(s, "x", None), "field access (fields off)", line=s.line, text=s.text)))
                if isinstance(s, Load) and s.x in self.lf.temps:
                    self.define_temp(s.x, None)
            elif isinstance(s, (Load, Store)):
                if isinstance(s, Load) and not s.addr and (s.ctag, s.field) in self.pr.field_size_of:
                    self.sized[s.x] = self.pr.field_size_of[(s.ctag, s.field)]
                br = self.ref(s.base)
                ctype = self.lf.ctypes.get(s.x) if isinstance(s, Load) and not s.addr else None
                if ctype is None and isinstance(s, Load) and s.addr:
                    pt = self.lf.ctypes.get(s.x)
                    ctype = pt.elem if isinstance(pt, CPtr) else None
                if ctype is None:
                    ctype = _place_ctype(s, self.lf)
                target, notes, err, through = self.nav(br, s.step, s.field, s.ctag, ctype, self.nm(s.base),
                                                       s.index)
                bt = self.mt(br)
                if err is not None and _config().array_pointers and root_of(br) in self.pr.refined and s.step in ("[]", "*") \
                        and bt is not None and len(bt.tgt) == 1 and bt.tgt[0][1].scalar and _is_int(bt.tgt[0][1]):
                    # a C pointer the proposal represents by an integer index with a relation
                    # (`top' == top - pool`): the relation check decides which element `*top` is
                    self.note(f"`{s.text}`: {self.nm(s.base)} is an index (a relation); the relation check "
                              f"follows it", **base)
                    err = None
                elif err is not None:
                    self.add(Constraint("", True, "Use", lhs=root_of(br), const=False, why=err, **base))
                for n_ in notes:
                    if n_.violation:
                        self.add(Constraint("", False, "Overflow", const=False, why=n_.text, **base))
                    else:
                        self.note(n_.text, **base)
                if s.index is not None:
                    ir = self.ref(s.index)
                    fi = self.floor_of(s.index)
                    if fi is not None and not isinstance(fi, Lit):
                        self.add(Constraint("", False, "Index", lhs=ir, tyop=("[]", fi, None, None),
                                            why=f"index {self.nm(s.index)} is {fi.text}" if fi.text != "usize" else "", **base))
                if isinstance(s, Load):
                    if (s.step in ("->", ".") and not s.addr and s.index is None
                            and s.base.name not in self.lf.temps):
                        self.loaded[s.x] = (s.base.name, s.step, s.field)
                    if br is not None and through is not None and err is None:
                        rt = root_of(br)
                        lost = (isinstance(rt, Slot) and rt.kind in (SK.PARAM, SK.SIG) and isinstance(br, Slot)
                                and through.kind in (TK.VEC, TK.ARRAY, TK.BOX, TK.STRING, TK.NAMED)
                                and not (rt.kind == SK.PARAM and rt.name in self.freed_always))
                        ok_w = mutable(through) and not lost
                        self.via[s.x] = self.via.get(s.base.name, []) + [(rt, ok_w, self.nm(s.base),
                                                               self.mt(br).tgt_text + (" (passed by value: writes are lost)" if lost else ""))]
                    r = target
                    if s.addr and s.step == "[]":
                        # &a[i]: the element, or the sub-slice &a[i..] — decided where it is used
                        elem = _addr(target, self.mt(target), s.x) if target is not None else None
                        r = ElemAddr(elem, br, s.index.value if isinstance(s.index, Lit) else None) \
                            if br is not None else None
                    elif s.addr and target is not None:
                        r = _addr(target, self.mt(target), s.x)
                    if s.x in self.lf.temps and self.define_temp(s.x, r):
                        continue
                    dst = self.ref(Var(s.x))
                    if dst is not None and r is not None:
                        self.add(Constraint("", True, "Copy", lhs=r, rhs=dst, what=f"the load into {s.x}", **base))
                    elif dst is not None and r is None and br is not None and err is None:
                        self.g.unchecked.append(Unchecked(self.f, s.line, s.text, f"{s.base}{s.step}{s.field}: no type for that field"))
                    continue
                # a store: the place must be writable — and so must every pointer on the way to it
                for root, ok_w, bname, btype in self.via.get(s.base.name, []):
                    if not ok_w:
                        self.add(Constraint("", True, "Mut", lhs=root, const=False, why=(
                            f"{self.nm(s.base)} is reached through {bname}, which is {btype}: the write "
                            f"needs a mutable reference all the way"), **base))
                if br is not None and err is None and through is not None and not s.init:
                    root = root_of(br)
                    by_value = isinstance(root, Slot) and root.kind in (SK.PARAM, SK.SIG) and isinstance(br, Slot) \
                        and through.kind in (TK.VEC, TK.ARRAY, TK.BOX, TK.STRING, TK.NAMED) \
                        and s.base.name not in self.freed            # writes before a free are not lost
                    # a C struct passed by value is a copy in C too: writes to it are local there as well
                    by_value = by_value and isinstance(self.lf.ctypes.get(s.base.name), CPtr)
                    ok = mutable(through) and not by_value
                    why = ("" if ok else
                           f"{self.nm(s.base)} is {self.mt(br).tgt_text}: writes through it are lost to the caller (passed by value)"
                           if by_value else f"{self.nm(s.base)} is {self.mt(br).tgt_text}, which cannot be written through")
                    self.add(Constraint("", True, "Mut", lhs=root, const=ok, why=why, **base))
                vr = self.flow(s.v, **base) if s.v is not None else None
                if target is not None and vr is not None:
                    self.add(Constraint("", True, "Copy", lhs=vr, rhs=target, what=f"the store to {_place_text(s)}", **base))
                elif target is not None and s.v is not None:
                    self.ill_flow(s.v, f"the value stored to {_place_text(s)}", **base)
                elif target is None and br is not None and err is None and s.step in ("->", "."):
                    self.g.unchecked.append(Unchecked(self.f, s.line, s.text, f"{s.base}{s.step}{s.field}: no type for that field"))
            elif isinstance(s, AddrOf):
                r = self.ref(s.y)
                a = _addr(r, self.mt(r), s.x) if r is not None else None
                if s.x in self.lf.temps and self.define_temp(s.x, a):
                    continue
                dst = self.ref(Var(s.x))
                if dst is not None and a is not None:
                    self.add(Constraint("", True, "Copy", lhs=a, rhs=dst, what=f"the address into {s.x}", **base))
            elif isinstance(s, StructLit):
                rust = self.pr.struct_rust.get(s.ctag)
                st = getattr(self.funcs, "structs", {}).get(s.ctag)
                for fname, v in s.fields.items():
                    fs_ = Slot(s.ctag, SK.FIELD, fname)
                    vr = self.flow(v, **base)
                    if fs_ in self.pr.types and vr is not None and not _config().fields:
                        self.g.opaque.append((self.f, Opaque(None, "field access (fields off)", line=s.line, text=s.text)))
                    elif fs_ in self.pr.types and vr is not None:
                        self.add(Constraint("", True, "Copy", lhs=vr, rhs=fs_, what=f"field {fname} of the literal", **base))
                d = None
                if rust is not None and st is not None:
                    d = Derived(self.f, s.x, s.text)
                    self.g.derived[d] = make(((s.x, st),), rust)
                if s.x in self.lf.temps and self.define_temp(s.x, d):
                    continue
                dst = self.ref(Var(s.x))
                if dst is not None and d is not None:
                    self.add(Constraint("", True, "Copy", lhs=d, rhs=dst, what=f"the struct literal into {s.x}", **base))
            elif isinstance(s, Free):
                r = self.ref(s.y)
                t = self.mt(r)
                if t is not None:
                    owned = t.structural and _owned(t.tree)
                    self.add(Constraint("", True, "Own", lhs=root_of(r), const=owned, why="" if owned else
                                        f"`{s.text}` frees {self.nm(s.y)}, but {self.nm(s.y)} is {t.tgt_text}, which does not own "
                                        f"its value (free needs Box, Vec, String, … — Rust drops it)", **base))
            elif isinstance(s, PtrArith) and _points_to_struct(s.base, self.lf, self.mt(self.ref(s.base))):
                # `p + sizeof(*p)` on a struct pointer: a C layout trick (one allocation holding the
                # struct and a buffer); safe Rust keeps them apart, so the result is not typed
                self.g.unchecked.append(Unchecked(self.f, s.line, s.text, "pointer arithmetic on a struct pointer "
                                                  "(a C layout trick): the result is not checked"))
                if s.x in self.lf.temps:
                    self.define_temp(s.x, None)
            elif isinstance(s, PtrArith) and self.element_index(s.offset) is not None:
                # `base + i * width` with width = size_of::<T>(): element i of base (generic code over a
                # `void *` buffer: `&mut base[i]`), decided like `&a[i]` where it is used
                idx = self.element_index(s.offset)
                br = self.flow(s.base, **base)
                target, notes, err, _ = self.nav(br, "[]", "", "", CVoid(), self.nm(s.base), idx)
                if err is not None:
                    self.add(Constraint("", True, "Use", lhs=root_of(br), const=False, why=err, **base))
                elem = _addr(target, self.mt(target), s.x) if target is not None else None
                r = ElemAddr(elem, br, idx.value if isinstance(idx, Lit) else None) if br is not None else None
                self.note(f"`{s.text}`: element {self.nm(idx)} of {self.nm(s.base)} (the offset is "
                          f"{self.nm(idx)} times the element size)", **base)
                if s.x in self.lf.temps and self.define_temp(s.x, r):
                    continue
                dst = self.ref(Var(s.x))
                if dst is not None and r is not None:
                    self.add(Constraint("", True, "Copy", lhs=r, rhs=dst, what=f"the pointer {s.x}", **base))
            elif isinstance(s, PtrArith):
                r = self.flow(s.base, **base)
                if s.x in self.lf.temps and self.define_temp(s.x, r):
                    self.note(f"pointer arithmetic on {self.nm(s.base)}: a sub-slice &{self.nm(s.base)}[{self.nm(s.offset)}..]", **base)
                    continue
                self.note(f"pointer arithmetic on {self.nm(s.base)}: a sub-slice or an index", **base)
                dst = self.ref(Var(s.x))
                if dst is not None and r is not None and dst != r:
                    self.add(Constraint("", True, "Copy", lhs=r, rhs=dst, what=f"the pointer {s.x}", **base))
            elif isinstance(s, TableRead):
                # an element of a read-only table: a value of the element's C type, in Rust that
                # type's default (`uint8_t` -> u8), as for the result of a cast
                ct = self.lf.ctypes.get(s.x)
                if isinstance(ct, CInt):
                    d = Derived(self.f, s.x, s.text)
                    self.g.derived[d] = ceil(RComp(default_rust(ct)), ct, s.x)
                    if _config().value_ranges:
                        self.ranges[s.x] = (s.lo, s.hi)
                    if s.x in self.lf.temps and self.define_temp(s.x, d):
                        continue
                    dst = self.ref(Var(s.x))
                    if dst is not None:
                        self.add(Constraint("", True, "Copy", lhs=d, rhs=dst, what=f"the table element {s.x}", **base))
            elif isinstance(s, Opaque):
                self.g.opaque.append((self.f, s))
                if s.x is not None and s.x in self.lf.temps:
                    self.define_temp(s.x, None)
            elif isinstance(s, Return):
                out = self.pr.tau_out(self.f)
                r = self.flow(s.y, **base) if s.y is not None else None
                if out is not None and r is not None:
                    self.add(Constraint("", True, "Return", lhs=r, rhs=out, what=f"the result of {self.f}", **base))
                elif out is not None:
                    self.ill_flow(s.y, f"the result of {self.f}", **base)
                if out is not None and isinstance(s.y, Var):
                    why, src_slot = _borrow_source(self.f, s.y, r, self.via, self.sig, self.pr, self.struct_lts, self.nm)
                    if why:
                        self.add(Constraint("", True, "Lifetime", lhs=out, rhs=src_slot, const=False, why=why, **base))
        if prev is not None:
            self._kill(prev)

    def external_params(self):
        """Rule External: a function callers outside the project can reach takes any C value of its
        parameters' types."""
        if (self.lf.public or self.f not in self.called) and self.pr.positional.get(self.f) and _config().external:
            for n, ct in self.lf.params:
                t = self.pr.types.get(Slot(self.f, SK.PARAM, n))
                if t is None or n in self.pr.absorbed.get(self.f, {}):
                    continue
                for leaf_c, comp, where in _scalar_positions(t, ct):
                    full = ceil(RComp(default_rust(leaf_c)), leaf_c, n)
                    part = MigType(((n, leaf_c),), ((n + "'", comp),), None, comp.text)
                    from .core import counterexample, subtype_verdict
                    if subtype_verdict(full, part) is False:
                        cx = counterexample(full, part)
                        held = (f"{comp.text} cannot hold e.g. {next(iter(cx.values()), '?')}" if cx
                                else f"{comp.text} does not hold them all (precision is lost)")
                        who = "is public: callers" if self.lf.public else "has no caller here: callers"
                        self.add(Constraint("", False, "External", lhs=Slot(self.f, SK.PARAM, n), const=False,
                                            why=f"{self.f} {who} may pass any C {leaf_c} as {where}, but {held}",
                                            func=self.f, stmt=f"param {n}", text=f"{self.f}({n})", line=0))


# rules that belong wholly to one condition (config.py): not generated when it is off
_CONDITION = {"Own": "free", "Lifetime": "lifetimes", "Nullable": "null"}


class _Rules:
    """The program-wide part of constraint generation: the constraints found so far (`g`) and their
    labels H1.., S1.. (`add` filters, rewrites and numbers each new constraint)."""

    def __init__(self, funcs: dict, pr: Proposal):
        self.funcs, self.pr = funcs, pr
        self.g = Generated([], [], {}, [], [])
        self.counter = {"H": 0, "S": 0}

    def drop(self, c: Constraint, flag: str):
        """A constraint of a condition that is off (config.py): not generated, and its statement is
        counted as opaque (the draft has no rule for it)."""
        self.g.opaque.append((c.func, Opaque(None, f"{c.rule} ({flag} off)", line=c.line, text=c.text)))

    def add(self, c: Constraint):
        if c.rule in _CONDITION and not getattr(_config(), _CONDITION[c.rule]):
            return self.drop(c, _CONDITION[c.rule])
        if c.hard and c.rule in ("Copy", "Call", "Return", "Call'") and (
                root_of(c.lhs) in self.pr.refined or root_of(c.rhs) in self.pr.refined):
            if not _config().relations:
                self.drop(c, "relations")
            return                                   # a relation decides this flow (refinement layer, VC2/VC5)
        if isinstance(c.lhs, ElemAddr):
            c.lhs = _resolve(c.lhs, type_of_ref(c.rhs, self.pr, self.g), self.pr, self.g)
            if c.lhs is None:
                return
        if c.hard and c.rule in ("Use", "Mut", "Own", "Lifetime", "Op"):
            pass
        elif c.hard and not isinstance(c.rhs, (Slot, Derived, Proj, Addr)):
            return                                   # into a literal-valued temporary: nothing to check
        t = type_of_ref(c.rhs, self.pr, self.g) if c.rhs is not None else None
        if c.hard and isinstance(c.lhs, LitRef) and t is not None and t.structural:
            if isinstance(t.src[0][1], CPtr) and c.lhs.value == 0:
                c.lhs = NullRef()                    # 0 where a pointer is expected is NULL
            else:
                # a C integer constant into an enum / Result / struct value: which value it stands
                # for is a relation (note 08), not something identity can check
                self.add(Constraint("", False, "Note", why=f"the constant {c.lhs.value} must denote a value "
                                    f"of {t.tgt_text} (give a relation)", func=c.func, stmt=c.stmt, text=c.text, line=c.line))
                return
        if c.hard and isinstance(c.lhs, LitRef) and not _config().lit:
            return self.drop(c, "lit")
        if c.hard and isinstance(c.lhs, NullRef) and not _config().null:
            return self.drop(c, "null")
        if c.hard and isinstance(c.lhs, NullRef):
            if t is not None and t.structural and t.tree.kind in (TK.VEC, TK.STRING):
                self.add(Constraint("", False, "Note", why=f"NULL as an empty {t.tgt_text}", func=c.func,
                                    stmt=c.stmt, text=c.text, line=c.line))
                return
            c.rule, c.const = "Null", bool(t is not None and t.structural and nullable(t.tree))
        k = "H" if c.hard else "S"
        self.counter[k] += 1
        c.label = f"{k}{self.counter[k]}"
        (self.g.hard if c.hard else self.g.soft).append(c)


def generate(funcs: dict, pr: Proposal) -> Generated:
    rules = _Rules(funcs, pr)
    g, add = rules.g, rules.add

    called = {s.f for lf_ in funcs.values() for s in lf_.walk() if isinstance(s, Call)}
    struct_lts = {pr.struct_rust[t]: len(l) for t, l in pr.struct_lts.items() if l}
    for slot, t in pr.types.items():
        # rule FieldLifetime: a field that borrows names a lifetime its struct declares
        if slot.kind == SK.FIELD and len(t.tgt) == 1:
            why = lifetimes.field_error(t.tgt_text, pr.struct_lts.get(slot.func, []), struct_lts)
            if why:
                add(Constraint("", True, "Lifetime", lhs=slot, const=False, why=f"field {slot.name}: {why}",
                               func=f"struct {pr.struct_rust.get(slot.func, slot.func)}",
                               stmt=f"field {slot.name}", text=f"{slot.name}: {t.tgt_text}", line=0))
    for f, lf in funcs.items():
        if f not in pr.positional:
            continue
        sig = _signature_types(f, lf, pr)
        out_t = pr.types.get(Slot(f, SK.RET))
        if pr.positional[f] and out_t is not None and len(out_t.tgt) == 1:
            # rule Sig: Σ(f) is a Rust signature only if the result's elided lifetimes are determined
            # by the parameters (lifetime elision; rustc E0106 otherwise)
            e = lifetimes.elision_error(sig, out_t.tgt_text, struct_lts, f)
            if e is not None:
                why, names = e
                # every borrowed parameter is part of the conflict: changing any of them (or the
                # result) can make the elision determined, so the core names them all
                params = [Slot(f, SK.PARAM, n) for n in names if Slot(f, SK.PARAM, n) in pr.types]
                add(Constraint("", True, "Lifetime", lhs=Slot(f, SK.RET), rhs=params[0] if params else None,
                               more=tuple(params[1:]), const=False, why=why,
                               func=f, stmt=f"signature of {f}", text=f"fn {f}(..) -> {out_t.tgt_text}", line=0))
        _FunctionRules(rules, f, lf, sig, called, struct_lts).run()
    return g


def _bytes_pair(ctype, comp) -> bool:
    """C char data as a Rust byte: the same 8 bits (the byte reinterpretation of core.Side)."""
    return isinstance(ctype, CInt) and ctype.bits == 8 and comp.text in ("u8", "i8")


def _owned(t: T) -> bool:
    if t.kind == TK.OPT:
        return _owned(t.inner)
    return t.kind in (TK.BOX, TK.VEC, TK.STRING, TK.RC, TK.NAMED, TK.ARRAY, TK.TUPLE)


def _scalar_positions(t: MigType, ctype):
    """(C leaf type, Rust scalar, words) for the scalar positions of a parameter's type."""
    from .core import leaf_label
    if t.identity and len(t.tgt) == 1 and (t.tgt[0][1].scalar or t.tgt[0][1].float) \
            and isinstance(ctype, (CInt, CFloat)) and not _bytes_pair(ctype, t.tgt[0][1]):
        yield ctype, t.tgt[0][1], "the argument"
    elif t.structural:
        for l in t.leaves():
            if isinstance(l.ctype, CInt) and not l.wrap and not _bytes_pair(l.ctype, l.comp):
                yield l.ctype, l.comp, f"the {leaf_label(l.path)}"


def _range(a):
    if isinstance(a, Lit):
        return a.value, a.value
    if isinstance(a, RComp) and a.bounds is not None:
        return a.bounds
    return None


def _ordered(facts, y, z) -> bool:
    """Whether an enclosing condition says y >= z (so y - z cannot go below 0)."""
    for cond, holds in facts:
        if cond is None or cond.z is None:
            continue
        a, b, op = cond.y, cond.z, cond.op
        if not holds:
            op = {"<": ">=", "<=": ">", ">": "<=", ">=": "<"}.get(op, op)
        if (a, b) == (y, z) and op in (">", ">=") or (a, b) == (z, y) and op in ("<", "<="):
            return True
    return False


def _value_range(s, fy, fz):
    """A tighter range for `y op z` than its type's, for shifts, masks and remainders by a constant."""
    ry = getattr(fy, "bounds", None) if isinstance(fy, RComp) else (fy.value, fy.value) if isinstance(fy, Lit) else None
    if isinstance(fy, tuple):
        ry = fy
    if s.op == ">>" and isinstance(s.z, Lit) and ry is not None and ry[0] >= 0:
        return ry[0] >> s.z.value, ry[1] >> s.z.value
    if s.op == "&" and isinstance(s.z, Lit) and s.z.value >= 0:
        return 0, s.z.value
    if s.op == "&" and isinstance(s.y, Lit) and s.y.value >= 0:
        return 0, s.y.value
    if s.op == "%" and isinstance(s.z, Lit) and s.z.value > 0 and ry is not None and ry[0] >= 0:
        return 0, s.z.value - 1
    return None


def _prim_risks(s, fy, fz, res, lf, facts=(), ranges=None) -> list:
    """Where C and Rust compute `y op z` differently although Rust accepts the types (soft):
    C promotes narrow operands to int, Rust computes in the operand type; shifts by the type's width
    or more; signedness changing `>>`, `/`, `%`; C's logical `!` on a Rust integer."""
    out = []
    if res is None or not _is_int(res):
        if s.op == "!" and s.z is None and isinstance(fy, RComp) and _is_int(fy):
            out.append(f"`{s.text}`: C's `!` is logical, Rust's `!` on {fy.text} is bitwise — write `== 0`, or make it bool")
        return out
    bits = rint_bits(res.text) if res.text in _RINTS else None
    lo, hi = res.bounds
    if s.op in ("<<", ">>") and isinstance(s.z, Lit) and bits is not None and s.z.value >= bits:
        out.append(f"`{s.text}`: shifting a {res.text} by {s.z.value} overflows in Rust (C computes in {s.ctype})")
    if (s.op in ("+", "-", "*", "<<") and isinstance(s.ctype, CInt) and bits is not None
            and c_bits(s.ctype) > bits and s.z is not None):
        ranges = ranges or {}
        ry = ranges.get(s.y.name) if isinstance(s.y, Var) and s.y.name in ranges else _range(fy)
        rz = ranges.get(s.z.name) if isinstance(s.z, Var) and s.z.name in ranges else _range(fz)
        if ry is not None and rz is not None:
            import itertools
            if s.op == "<<":
                cand = [a << max(0, min(b, 64)) for a, b in itertools.product(ry, rz)]
            else:
                f_ = {"+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b}[s.op]
                cand = [f_(a, b) for a, b in itertools.product(ry, rz)]
            if s.op == "-" and _ordered(facts, s.y, s.z):
                cand = [max(c, 0) for c in cand]       # guarded by `y >= z` (the enclosing condition)
            if min(cand) < lo or max(cand) > hi:
                bad = min(cand) if min(cand) < lo else max(cand)
                if s.ctype.signed:
                    out.append(f"`{s.text}`: C computes this in {s.ctype} (it can be {bad}); in {res.text} it "
                               f"{'underflows' if bad < lo else 'overflows'} — convert the operands first")
                else:
                    out.append(f"`{s.text}`: C computes this in {s.ctype}, which wraps around; in {res.text} Rust "
                               f"checks for {'underflow' if bad < lo else 'overflow'} — use wrapping_{ {'+': 'add', '-': 'sub', '*': 'mul', '<<': 'shl'}[s.op]} or a wider type")
    yc = lf.ctypes.get(s.y.name) if isinstance(s.y, Var) else None
    if s.op in (">>", "/", "%") and isinstance(yc, CInt) and (lo < 0) != yc.signed:
        out.append(f"`{s.text}`: C's {s.op} is {'signed' if yc.signed else 'unsigned'} here, Rust's on "
                   f"{res.text} is {'signed' if lo < 0 else 'unsigned'} — the results differ for some values")
    return out


def _points_to_struct(v, lf: LFunction, t) -> bool:
    """Whether `v` points at a struct — by its C type (`struct s *`) or, for a `void *` (malloc),
    by its proposed Rust type (`Box<S>`, `&mut S`, `Option<Rc<RefCell<S>>>`)."""
    ct = lf.ctypes.get(v.name) if isinstance(v, Var) else None
    if isinstance(ct, CPtr) and isinstance(ct.elem, CStruct):
        return True
    tree = t.tree if t is not None and t.structural else None
    while tree is not None and tree.kind in (TK.OPT, TK.REF, TK.BOX, TK.RC, TK.RAW, TK.CELL):
        tree = tree.inner
    return tree is not None and tree.kind == TK.NAMED


_FBITS = {"f32": 32, "f64": 64}


def _float_risks(s, res) -> list:
    """Where C and Rust round a float operation differently although Rust accepts the types: C
    evaluates in its operation type (a `float` operand meeting a `double` — a double literal such as
    `2.0` too — is computed in double), Rust in the operands' type. (FLT_EVAL_METHOD 0: x86-64,
    AArch64.)"""
    if not (isinstance(res, RComp) and res.float and isinstance(s.ctype, CFloat) and s.op in ("+", "-", "*", "/")):
        return []
    if s.ctype.bits == _FBITS[res.text]:
        return []
    return [f"`{s.text}`: C computes this in {s.ctype}, Rust in {res.text} — the results round differently"
            f" (and overflow to ±∞ at different magnitudes); {'convert the operands to f64' if s.ctype.bits > 32 else 'compute in f32'}"
            f" to match C"]


def _conversion_notes(s, frm, what: str) -> list:
    """Float ↔ integer conversions: C and Rust agree only on part of the values."""
    to = s.ctype
    if isinstance(frm, CFloat) and isinstance(to, CInt):
        return [f"`{s.text}`: {what} → {to}: C truncates and is undefined for NaN, ±∞ and values out of "
                f"range; Rust's `as` saturates (NaN → 0) — they agree only on finite in-range values"]
    if isinstance(frm, CInt) and isinstance(to, CFloat):
        mant = {32: 24, 64: 53, 80: 64, 128: 113}[to.bits]
        if c_bits(frm) - (1 if frm.signed else 0) > mant:
            return [f"`{s.text}`: {what} → {to} rounds integers beyond 2^{mant} (same in C and Rust's `as`)"]
    if isinstance(frm, CFloat) and isinstance(to, CFloat) and to.bits < frm.bits:
        return [f"`{s.text}`: {frm} → {to} rounds, and overflows to ±∞ beyond the {to} range "
                f"(same in C and Rust's `as`)"]
    return []


def _freed_always(lf) -> set:
    """The parameters `free(p)` gives up on every path: a top-level statement of the body, with no
    `return` before it (at the top level, or nested in a statement before it)."""
    out, params = set(), {n for n, _ in lf.params}
    for i, st in enumerate(lf.body):
        if isinstance(st, Free) and isinstance(st.y, Var) and st.y.name in params:
            if not any(isinstance(r, Return) for r in _walk_all(lf.body[:i])):
                out.add(st.y.name)
    return out


def _walk_all(body):
    """Every statement of a body, nested ones included."""
    for s in body:
        yield s
        if isinstance(s, If):
            yield from _walk_all(s.then)
            yield from _walk_all(s.els)
        elif isinstance(s, While):
            yield from _walk_all(s.body)


def _exits(body) -> bool:
    """Whether every path through `body` ends in a return (the lowered language has no break,
    continue or goto)."""
    if not body:
        return False
    last = body[-1]
    return isinstance(last, Return) or (isinstance(last, If) and _exits(last.then) and _exits(last.els))


def _null_tested(lf: LFunction) -> set:
    """Pointer variables the function compares with NULL or uses as a condition."""
    out = set()
    for s in lf.walk():
        if isinstance(s, Prim) and (isinstance(s.y, Null) or isinstance(s.z, Null)):
            v = s.z if isinstance(s.y, Null) else s.y
            if isinstance(v, Var):
                out.add(v.name)
        if isinstance(s, (If, While)) and isinstance(s.cond, Var) and isinstance(lf.ctypes.get(s.cond.name), CPtr):
            out.add(s.cond.name)
    return out


def type_of_ref(r, pr: Proposal, g: "Generated") -> MigType | None:
    if isinstance(r, ElemAddr):
        return type_of_ref(r.elem if r.elem is not None else r.sub, pr, g)
    if isinstance(r, Slot):
        return pr.types.get(r)
    if isinstance(r, Derived):
        return g.derived.get(r)
    if isinstance(r, (Proj, Addr)):
        return r.mt
    return None


def _structural(r, pr, g) -> bool:
    t = type_of_ref(r, pr, g)
    return t is not None and t.structural


def _addr(r, t: MigType | None, x: str):
    """`&r`: a `&mut` of r's type, sharing r's leaves."""
    if r is None or t is None or not (t.structural or t.identity and len(t.tgt) == 1 and t.tgt[0][1].scalar):
        return None
    inner = str(t.tree) if t.structural else t.tgt[0][1].text
    return Addr(r, MigType(((x, CPtr(t.src[0][1])),), ((x + "'", RComp("&mut " + inner)),), None, "&mut " + inner))


def _is_ptr(a, lf: LFunction) -> bool:
    if isinstance(a, Null):
        return True
    return isinstance(a, Var) and isinstance(lf.ctypes.get(a.name), CPtr)


def _place_ctype(s, lf: LFunction):
    """The C type of the place a Load/Store accesses."""
    tb = lf.ctypes.get(s.base.name)
    if s.step in ("[]", "*"):
        return tb.elem if isinstance(tb, CPtr) else None
    st = tb.elem if s.step == "->" and isinstance(tb, CPtr) else tb
    try:
        return st.field(s.field) if isinstance(st, CStruct) else None
    except KeyError:
        return None


def _place_text(s) -> str:
    if s.step == "[]":
        return f"{s.base}[{s.index}]"
    if s.step == "*":
        return f"*{s.base}"
    return f"{s.base}{s.step}{s.field}"

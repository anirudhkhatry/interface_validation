"""Slots, type references and constraints (docs/migration_types (1).pdf §2–3).

A *slot* is a proposed migration type (a parameter, a result, a relevant local, a struct field);
a temporary's type is *derived*. Typing rules turn statements into `Constraint`s between type
references (slots, derived types, literals, projections of structural values, addresses); a
`Proposal` holds the proposed types, and `Generated` what the rules produced.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from .core import MigType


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
    text: str            # the source expression it holds

    @property
    def label(self) -> str:
        return f"Γ({self.name}) in {self.func} (derived: {self.text})"


@dataclass(frozen=True)
class LitRef:
    value: int
    ctype: object         # the source type of the literal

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


@dataclass
class Proposal:
    types: dict                 # Slot -> MigType
    positional: dict            # func -> bool
    param_order: dict           # func -> [source parameter names]
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    struct_rust: dict = field(default_factory=dict)   # source struct key -> target struct name
    fixed: set = field(default_factory=set)           # slots of pinned (externally fixed) signatures
    refined: set = field(default_factory=set)         # slots with a relation: their flows are not checked (opaque)
    groups: dict = field(default_factory=dict)        # func -> {source param: (group name, target type)} (not checked)
    unsafe: list = field(default_factory=list)        # slots whose target type is not allowed (e.g. unsafe Rust)
    unsafe_free: list = field(default_factory=list)   # those the proposal may change (not pinned)
    field_len: dict = field(default_factory=dict)     # (struct, field) -> the sequence field it is the length of
    struct_lts: dict = field(default_factory=dict)    # source struct tag -> lifetimes its target mapping declares
    absorbed: dict = field(default_factory=dict)      # func -> {source param: sequence param it is the length of}
    generics: dict = field(default_factory=dict)      # func -> its type parameters ("generics": ["T"])
    struct_generics: dict = field(default_factory=dict)  # source struct tag -> type parameters of its mapping
    size_of: dict = field(default_factory=dict)       # func -> {source param: type parameter it is the size of}
    field_size_of: dict = field(default_factory=dict) # (struct, field) -> type parameter it is the size of

    def sigma_in(self, f: str, i: int) -> Slot | None:
        if not self.positional.get(f):
            return None
        n = self.param_order[f][i]
        if n in self.groups.get(f, {}):
            return None                     # a group member: the group's relation, not checked
        return Slot(f, SK.PARAM, n)

    def tau_out(self, f: str) -> Slot | None:
        s = Slot(f, SK.RET)
        return s if s in self.types else None


@dataclass
class Constraint:
    label: str            # H1, S1, ...
    hard: bool
    rule: str             # Copy, Call, Call', Prim, Return
    func: str
    stmt: str             # the lowered statement
    text: str             # the source it came from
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

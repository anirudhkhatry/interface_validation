"""The checker's additions over the draft (docs/migration_types (1).pdf) as conditions: one flag per
slide of docs/slides_mtypes_rules. All on (the default) is the checker as it is; all off is the draft.
A flag that is off makes the checker behave as the draft does for that construct: no constraint is
generated and the statement is counted as opaque (or the call as unchecked), or, where the draft has a
different verdict rather than none, that verdict (noted per flag below).

    check_proposal(funcs, doc, config=CheckerConfig.draft().replace(lit=True))

The configuration in force is a context variable (`current()`), set by `check_proposal` for the
duration of one check, so the rules deep in core.py (byte reinterpretation, `&mut` variance) read it
without every function taking a parameter.
"""
from __future__ import annotations

import contextlib
import contextvars
import dataclasses
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class CheckerConfig:
    lit: bool = True             # A constant must fit the Rust type (LitRef flows); off: no constraint, opaque
    conv: bool = True            # C converts silently, Rust needs `as`; off: an implicit conversion is a plain
                                 # copy (the draft's hard flow: a different verdict, rejected)
    as_obligation: bool = True   # values that fit can still need a cast (`res.conversions`); off: none listed
    byte: bool = True            # a C char is a byte (x' = x mod 256); off: identity on chars (a different verdict)
    mut_invariance: bool = True  # behind `&mut` the types must be equal; off: covariant, compared by value
    null: bool = True            # NULL needs an Option (Null, Nullable); off: no constraint, opaque
    free: bool = True            # only an owner can be freed (Own); off: no constraint, opaque
    fields: bool = True          # struct fields typed once (field loads / stores / literals, their Mut);
                                 # off: no constraint, opaque
    len_of: bool = True          # a (pointer, length) pair is one slice at calls; off: a call to a function
                                 # with a `len_of` parameter is Call' (arguments unchecked)
    lifetimes: bool = True       # Lifetime constraints (elision, borrow source, fields); off: none
    icall: bool = True           # calls through function pointers (ICall, fn values, fn-pointer types);
                                 # off: unchecked, function values untyped, fn types not validated
    all_cores: bool = True       # every independent core per round; off: one core
    safe: bool = True            # safe Rust only (raw pointers etc. make a proposal invalid); off: listed only
    external: bool = True        # public / uncalled functions receive any C value (soft); off: none
    wf: bool = True              # well-formedness errors on types that parse (Option for an integer, float
                                 # precision, struct names, len_of of a non-slice, sequences in a signature);
                                 # off: they are warnings and the proposal is solved
    relations: bool = True       # the refinement layer (relations, VC2 / VC5); off: not run, and the flows it
                                 # would decide are counted as opaque
    # the additions of the mtypes-generics-relations branch over the main tree (off: the checker before
    # the commit that added them). Three live in the lowering (generics' `p - n`, array_pointers'
    # `p - q`, float_compound, const_tables): lower under the configuration too,
    # `lower_source(src, config=...)`, or the lowering is the default's.
    generics: bool = True        # generic functions and structs ("generics": ["T"], `Queue<'a, T>`,
                                 # {"size_of": "T"}, an array for a one-element parameter, `p - n` lowered
                                 # as a subtraction) (8e61c5e); off: "generics" is ignored, T an unknown type
    array_pointers: bool = True  # C pointers into arrays by allocation and offset (6177375): `p - q` in C,
                                 # `&a[k]`, `p + k`, `p - q`, casts in relations, a pointer as an index;
                                 # off: `p - q` opaque, per-state uninterpreted pointer arithmetic
    dyn_any: bool = True         # unsized coercion of a sized type behind a pointer to dyn Any (22a2772);
                                 # off: incompatible
    float_compound: bool = True  # `a[i] op= e`, `p->f op= e`, `x op= e` on floats lowered (60153ef);
                                 # off: opaque
    const_tables: bool = True    # a fully indexed read of a constant (N-D) table is a value of its element
                                 # type (796d9c0); off: opaque
    # the checker's local static analyses (off: the purely type-based reading the PDF describes, with
    # `relations` off too: CheckerConfig.no_static_analysis())
    dead_stores: bool = True     # `x := c` no path reads constrains no type (lower.dead_constant_stores);
                                 # off: every constant store constrains its slot
    null_narrow_vars: bool = True    # a variable tested against NULL flows as its Some / non-null value
                                     # (rules._null_tested, _FunctionRules.flow); off: no narrowing
    null_narrow_fields: bool = True  # flow-sensitive NULL facts on fields (`if (d->id) f(d->id)`:
                                     # _cond_places / _kill / _survivors, nonnull / loaded); off: none
    value_ranges: bool = True    # value ranges tighter than the type (`x >> 4`, `x & 0xF`, table bounds)
                                 # and the enclosing condition (`a - b` under `a >= b`) for the overflow
                                 # checks (rules._value_range); off: ranges from the types only
    path_facts: bool = True      # refinement layer: straight-line facts (x == e after x := e) and the
                                 # enclosing conditions (refine stmt_facts / walk conds); off: no facts
                                 # beyond requires and invariants

    @classmethod
    def names(cls) -> list:
        """The flags in slide order."""
        return [f.name for f in fields(cls)]

    @classmethod
    def draft(cls) -> "CheckerConfig":
        return cls(**{n: False for n in cls.names()})

    STATIC = ("dead_stores", "null_narrow_vars", "null_narrow_fields", "value_ranges", "path_facts")

    @classmethod
    def no_static_analysis(cls) -> "CheckerConfig":
        """Every condition on except the local static analyses and the refinement layer (`relations`):
        the purely type-based checker the PDF describes."""
        return cls(**{n: n not in cls.STATIC + ("relations",) for n in cls.names()})

    # Rule Null-Live, a Rust rule, not a C analysis: a C store of NULL (or another constant) that no read
    # sees (overwritten, or never used) constrains no type. In Rust it is the deferred initialisation
    # `let p;` with the value assigned later, so the NULL never becomes a Rust value (satc's
    # `double *nw = NULL; nw = alloca(..)`, `dict = NULL;` at the end of dict_destroy). Implemented by
    # the condition `dead_stores`.
    NULL_LIVE = ("dead_stores",)

    @classmethod
    def types_with_null_live(cls) -> "CheckerConfig":
        """The type layer only (no_static_analysis: no VCs, no other analysis) plus rule Null-Live."""
        return cls.no_static_analysis().replace(**{n: True for n in cls.NULL_LIVE})

    def replace(self, **kw) -> "CheckerConfig":
        return dataclasses.replace(self, **kw)

    def off(self) -> list:
        return [n for n in self.names() if not getattr(self, n)]


DEFAULT = CheckerConfig()
_CURRENT: contextvars.ContextVar = contextvars.ContextVar("mtypes_config", default=DEFAULT)


def current() -> CheckerConfig:
    return _CURRENT.get()


@contextlib.contextmanager
def using(config: CheckerConfig | None):
    """Run a block under `config` (None: leave the current one)."""
    if config is None:
        yield current()
        return
    tok = _CURRENT.set(config)
    try:
        yield config
    finally:
        _CURRENT.reset(tok)

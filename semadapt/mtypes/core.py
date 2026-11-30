"""Migration types ⟨x : T ↦ x′ : T′ | ψ(x, x′)⟩ and their meaning (docs/migration_types (1).pdf §1).

The source side is a tuple of named source values (one for an ordinary slot, all parameters for a
non-positional signature); the target side is a tuple of named target components. `rel` is ψ as
text (None = identity, only for one source value and one target component). Scalar target
components denote value ranges (`.bounds`); every other target type is *opaque* or *structural*
(its meaning is element-wise: `MigType.leaves`).

What a source and a target language mean (their values, conversions, relation syntax, type trees)
comes from the hooks of `LANG`, which a language pair registers (`semadapt.mtypes.c_to_rust`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import z3


class Language:
    """The hooks a source → target language pair supplies; `register` sets them.

    Values:    src_leaves(name, t) -> [(name, leaf type)]; src_var(name, t) / tgt_var(name, comp) ->
               z3 term; in_src(x, t) -> z3 Bool (x is a value of source type t); convert(x, frm, to)
               (the source's conversion); convert_flow(x, frm, to) (the conversion on a flow);
               comp(text) -> a target component (.text, .scalar, .float, .bounds);
               relation(text, env) -> ψ as a z3 Bool; identity(comp, ctype, xs, ys) -> [z3 Bool]
               (the identity relation of one source value and one target component).
    Shapes:    tree(text) (a structural target type); leaves(tree, ctype) -> [leaf with .comp, .path];
               tree_mismatch(tree_a, tree_b); comparable(src_a, src_b); float_mismatch(ca, a, cb, b);
               coerces(text_a, text_b); structural_formula(a, b, bounds_a, bounds_b, tag);
               structural_counterexample(a, b).
    Checking:  decided_by(c) (the reference(s) whose shapes decide a constant constraint: a tuple for
               all of them, else one); special_witness(c, pr, gen) -> (True, witness) | (False, None);
               conversions(c, pr, gen) -> [note]; check_soft(pr, gen) -> [SoftResult].
    Reporting: src_name (the source language's name in messages); const_rules (rules decided by a constant, explained by `why`); explain(c, pr, gen)
               -> text | None; value_note(ta, tb, witness) -> text | None; relation_help(errors)
               -> text | None; family(t) -> what a value of type t holds; representation_hint(families)
               -> text | None; unsafe_title; conversions_title; signature(f, lf, pr); compile_stubs(signatures)
               -> [error] with stubs_label / stubs_key (its line and JSON key in the report).
    """


LANG = Language()


def register(**hooks):
    for k, v in hooks.items():
        setattr(LANG, k, v)


class MTypeError(Exception):
    pass


# IEEE 754 values (rounding, ±0, ±∞, NaN) for float migration types and float relations: z3's
# floating-point theory, round-to-nearest-even (the default rounding mode)
RNE = z3.RNE()


def _to_fp(e, sort):
    """An integer or float term as a float of `sort` (rounded to nearest even)."""
    if z3.is_fp(e):
        return e if e.sort() == sort else z3.fpToFP(RNE, e, sort)
    return z3.fpToFP(RNE, z3.ToReal(_as_int(e)), sort)


def _wider(*sorts):
    """The widest of some float sorts."""
    return max(sorts, key=lambda q: q.ebits() + q.sbits())


def model_value(m, v):
    """A model value as Python data: an int, a float (`nan`, `inf` included)."""
    x = m.eval(v, model_completion=True)
    if z3.is_fp_value(x):
        if x.isNaN():
            return float("nan")
        if x.isInf():
            return float("-inf") if x.isNegative() else float("inf")
        r = m.eval(z3.fpToReal(x), model_completion=True).as_fraction()
        return -0.0 if x.isZero() and x.isNegative() else float(r)
    return x.as_long()


def _split_top(s: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for i, ch in enumerate(s):
        if ch in "(<[":
            depth += 1
        elif ch in ")]" or (ch == ">" and not (i > 0 and s[i - 1] == "-")):   # `->` is no bracket
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def parse_target(text: str, default_name: str) -> tuple:
    """`"usize"` -> ((default_name', usize),); `"(x: i32, y: i32)"` -> ((x, i32), (y, i32));
    `"(i32, i32)"` -> ((default_name_0, i32), (default_name_1, i32))."""
    text = text.strip()
    if text.startswith("(") and text.endswith(")") and text != "()":
        items = _split_top(text[1:-1])
        comps = []
        for i, it in enumerate(items):
            m = re.match(r"^([A-Za-z_]\w*)\s*:(?!:)\s*(.+)$", it)
            name, ty = (m.group(1), m.group(2)) if m else (f"{default_name}_{i}", it)
            comps.append((name, LANG.comp(ty.strip())))
        return tuple(comps)
    return ((default_name + "'", LANG.comp(text)),)


# ------------------------------------------------------------------ migration types


@dataclass(frozen=True)
class MigType:
    src: tuple          # ((name, source type), ...)
    tgt: tuple          # ((name, target component), ...)
    rel: str | None = None
    tgt_text: str = ""  # as proposed (for printing)

    @property
    def identity(self) -> bool:
        return self.rel is None

    def floor(self):
        """⌊τ⌋: the target type, when it is a single component."""
        return self.tgt[0][1] if len(self.tgt) == 1 else None

    @property
    def structural(self) -> bool:
        """An identity type of one source value whose target is not a scalar (a reference, a
        sequence, an option, …): its meaning is element-wise (see `leaves`)."""
        return (self.identity and len(self.src) == 1 and len(self.tgt) == 1 and not self.tgt[0][1].scalar
                and not self.tgt[0][1].float)        # floats compare by value set (LANG.float_mismatch)

    @property
    def tree(self):
        return LANG.tree(self.tgt[0][1].text) if len(self.tgt) == 1 else None

    def leaves(self) -> list:
        """The scalar leaves of a structural type, in a fixed order: [Leaf]."""
        if not self.structural:
            return []
        return list(LANG.leaves(self.tree, self.src[0][1]))

    def bound_slots(self) -> list:
        """One target component per symbolic (lo, hi) pair of the SMT encoding: the components of a flat
        type, the scalar leaves of a structural one (opaque components have none)."""
        if self.structural:
            return [l.comp for l in self.leaves()]
        return [c for _, c in self.tgt]

    def __str__(self):
        srcs = ", ".join(str(t) for _, t in self.src)
        srcs = srcs if len(self.src) == 1 else f"({srcs})"
        if self.identity:
            return f"{srcs} ↦ {self.tgt_text or self.tgt[0][1].text}"
        names = ", ".join(n for n, _ in self.src)
        tn = ", ".join(n for n, _ in self.tgt)
        return f"⟨{names} : {srcs} ↦ {tn} : {self.tgt_text} | {self.rel}⟩"


def make(src: tuple, target_text: str, rel: str | None = None) -> MigType:
    name = src[0][0] if len(src) == 1 else "args"
    tgt = parse_target(target_text, name)
    if rel is None and not (len(src) == 1 and len(tgt) == 1):
        raise MTypeError(f"`{target_text}` for ({', '.join(n for n, _ in src)}) needs a relation")
    mt = MigType(tuple(src), tgt, rel, target_text.strip())
    if rel is not None:
        # read the relation now, so one it cannot express makes the proposal invalid at load time
        # (it would otherwise be read only when a constraint uses the slot, or never)
        xs = [LANG.src_var(f"make!c!{ln}", lt) for n, t in mt.src for ln, lt in LANG.src_leaves(n, t)]
        ys = [LANG.tgt_var(f"make!r!{n}", c) for n, c in mt.tgt]
        try:
            Side(mt, xs, ys, concrete_bounds(mt)).holds()
        except MTypeError:
            raise
        except (z3.Z3Exception, TypeError, ValueError, KeyError) as e:
            raise MTypeError(f"relation `{rel}` does not type-check: {e}")
    return mt


def ceil(comp, ctype, name: str = "v") -> MigType:
    """⌈T′⌉_T: the identity migration type of target type T′ for a source of type T."""
    return MigType(((name, ctype),), ((name + "'", comp),), None, comp.text)


# ------------------------------------------------------------------ meaning as z3


def _as_int(e):
    return z3.If(e, 1, 0) if z3.is_bool(e) else e


def _as_bool(e):
    if z3.is_fp(e):
        return z3.Not(z3.fpIsZero(e))           # a float is true unless ±0 (NaN is true)
    return e if z3.is_bool(e) else e != 0


class Side:
    """The z3 view of one migration type over given source/target variables.

    `xs`: z3 terms for the source leaves (in `LANG.src_leaves` order); `ys`: one z3 Int per target
    component; `bounds`: per component (lo, hi) z3 terms (symbolic during checking, concrete for
    counterexamples) or None for opaque components."""

    def __init__(self, mt: MigType, xs: list, ys: list, bounds: list):
        self.mt, self.xs, self.ys, self.bounds = mt, xs, ys, bounds

    def holds(self):
        """In_T(x) ∧ In_T′(x′) ∧ ψ(x, x′)."""
        parts = []
        leaves = [lt for n, t in self.mt.src for _, lt in LANG.src_leaves(n, t)]
        parts += [LANG.in_src(x, lt) for x, lt in zip(self.xs, leaves)]
        for y, b in zip(self.ys, self.bounds):
            if b is not None:
                parts += [b[0] <= y, y <= b[1]]
        if self.mt.identity:
            parts += LANG.identity(self.mt.tgt[0][1], self.mt.src[0][1], self.xs, self.ys)
        else:
            env = {}
            names = [ln for n, t in self.mt.src for ln, _ in LANG.src_leaves(n, t)]
            env.update(zip(names, self.xs))
            for (n, _), y in zip(self.mt.tgt, self.ys):
                env[_primed(n)] = y              # a target component is always `n'`, and `n` too
                env.setdefault(n, y)             # unless that is a source name (then `n` is the source value)
            if names == ["ret"] and len(self.ys) == 1:
                # a result may also be called `result` / `result'` (as in the relation syntax)
                env.setdefault("result", self.xs[0])
                env.setdefault("result'", self.ys[0])
            parts.append(LANG.relation(self.mt.rel, env))
        return z3.And(*parts) if parts else z3.BoolVal(True)


def _primed(n: str) -> str:
    return n if n.endswith("'") else n + "'"


def shape_mismatch(a: MigType, b: MigType) -> str | None:
    """Why ⟦a⟧ and ⟦b⟧ cannot be compared component-wise (None if they can)."""
    if a.structural or b.structural:
        if not (a.structural and b.structural):
            return f"target types {a.tgt_text or a.tgt[0][1].text} and {b.tgt_text or b.tgt[0][1].text} are incompatible"
        return LANG.tree_mismatch(a.tree, b.tree)
    sa = [t for _, t in a.src]
    sb = [t for _, t in b.src]
    if len(sa) != len(sb):
        return f"{len(sa)} source values vs {len(sb)}"
    for x, y in zip(sa, sb):
        if not LANG.comparable(x, y):
            return f"source types {x} and {y} differ"
    if len(a.tgt) != len(b.tgt):
        return f"{len(a.tgt)} target components vs {len(b.tgt)}"
    for (_, x), (_, y) in zip(a.tgt, b.tgt):
        if x.float or y.float:
            why = LANG.float_mismatch(a.src[0][1] if len(a.src) == 1 else None, x,
                                      b.src[0][1] if len(b.src) == 1 else None, y)
            if why:
                return why
            continue
        if x.scalar != y.scalar or (not x.scalar and not LANG.coerces(x.text, y.text)):
            return f"target types {x.text} and {y.text} are incompatible"
    return None


def subtype_formula(a: MigType, b: MigType, bounds_a: list, bounds_b: list, tag: str):
    """τA <: τB as a closed z3 formula over the given (possibly symbolic) target bounds:
    ∀x, x′. ⟦τA⟧(x, x′) ⇒ ⟦τB⟧(conv(x), x′). The source value is converted by the source
    language's own rules when the two source types differ (`LANG.convert_flow`)."""
    if shape_mismatch(a, b):
        return z3.BoolVal(False)
    if a.structural:
        return LANG.structural_formula(a, b, bounds_a, bounds_b, tag)
    xs, xsb = [], []
    for (n, ta), (_, tb) in zip(a.src, b.src):
        for ln, lt in LANG.src_leaves(n, ta):
            v = LANG.src_var(f"{tag}!c!{ln}", lt)
            xs.append(v)
            xsb.append(LANG.convert_flow(v, lt, tb))
    ys = [LANG.tgt_var(f"{tag}!r!{n}", c) for n, c in a.tgt]
    lhs = Side(a, xs, ys, bounds_a).holds()
    rhs = Side(b, xsb, ys, bounds_b).holds()
    return z3.ForAll(xs + ys, z3.Implies(lhs, rhs)) if xs + ys else z3.Implies(lhs, rhs)


def concrete_bounds(mt: MigType) -> list:
    return [c.bounds for c in mt.bound_slots()]


def counterexample(a: MigType, b: MigType) -> dict | None:
    """A pair (x, x′) allowed by a but not by b, as {name: value}; None if a <: b."""
    if shape_mismatch(a, b):
        return None
    if a.structural:
        return LANG.structural_counterexample(a, b)
    xs, xsb, names = [], [], []
    for (n, ta), (_, tb) in zip(a.src, b.src):
        for ln, lt in LANG.src_leaves(n, ta):
            v = LANG.src_var(f"c!{ln}", lt)
            xs.append(v)
            names.append(ln)
            xsb.append(LANG.convert_flow(v, lt, tb))
    ys = [LANG.tgt_var(f"r!{n}", c) for n, c in a.tgt]
    s = z3.Optimize()   # prefer small witnesses (x = -1 rather than x = -2^31)
    s.add(Side(a, xs, ys, concrete_bounds(a)).holds())
    s.add(z3.Not(Side(b, xsb, ys, concrete_bounds(b)).holds()))
    for v in xs + ys:
        if not z3.is_fp(v):
            s.minimize(z3.If(v >= 0, v, -v))
    if s.check() != z3.sat:
        return None
    m = s.model()
    out = {n: model_value(m, x) for n, x in zip(names, xs)}
    for (n, c), y in zip(a.tgt, ys):
        if (c.scalar or c.float) and not (a.identity and len(xs) == 1):
            out[n if n not in out else _primed(n)] = model_value(m, y)
    return out


def subtype_verdict(a: MigType, b: MigType, timeout_ms: int = 10000):
    """True / False / None (the solver could not decide: quantifiers, non-linear relations)."""
    if shape_mismatch(a, b):
        return False
    s = z3.Solver()
    s.set("timeout", timeout_ms)
    s.add(z3.Not(subtype_formula(a, b, concrete_bounds(a), concrete_bounds(b), "c")))
    r = s.check()
    return True if r == z3.unsat else False if r == z3.sat else None


def is_subtype(a: MigType, b: MigType) -> bool:
    """Whether a <: b is proved (undecided counts as not proved; use subtype_verdict to tell)."""
    return subtype_verdict(a, b) is True


def group_members(key: str) -> tuple | None:
    """The C parameters of a parameter-group key `"(data, length)"` of a proposal, or None if the key
    is a single parameter. The one place group keys are read."""
    key = key.strip()
    if not key.startswith("("):
        return None
    return tuple(m.strip() for m in key[1:-1].split(",") if m.strip())



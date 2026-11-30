"""Step 4 (Check): the proposal and the hard constraints as labelled SMT facts (note §3).

Every type reference r (a proposed slot, or a derived temporary) gets symbolic bounds lo_r,j / hi_r,j
for each scalar target component and a Boolean shape_r; its fact P[r] fixes them to the proposed
type. A hard constraint A <: B is asserted as shape_A ∧ shape_B ⇒ ∀x, x′. ⟦A⟧ ⇒ ⟦B⟧ over the
symbolic bounds, so an unsat core names both the constraint and the proposed types that break it.

SAT: the proposal is accepted. UNSAT: a minimal core (deletion-based), then the hard constraints of
that core are set aside and the solver is asked again, until the rest is satisfiable — so every
independent conflict is reported in one round. Soft constraints are checked on concrete types.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import z3

from .core import (MigType, Side, c_convert, compat, concrete_bounds, counterexample,
                   shape_mismatch, src_leaves, subtype_formula, subtype_verdict)
from .rules import (Addr, Constraint, Derived, ElemAddr, Generated, LitRef, Proj, Proposal, Slot,
                    root_of, type_of_ref)
from .config import current as _config


@dataclass
class Core:
    constraints: list          # [Constraint]
    facts: list                # [Slot | Derived]
    witnesses: dict            # constraint label -> counterexample dict, or a shape reason
    pinned: list = field(default_factory=list)   # facts that are pinned slots (the core has no free one)


@dataclass
class SoftResult:
    constraint: Constraint
    ok: bool
    why: str = ""


@dataclass
class CheckResult:
    status: str                # "accepted" | "rejected" | "unknown" | "invalid"
    cores: list = field(default_factory=list)
    soft: list = field(default_factory=list)
    refine: object = None                             # refine.RefineResult when the proposal has relations
    conversions: list = field(default_factory=list)   # [(Constraint, note)]: local conversions the
                                                      # accepted hard constraints rely on


def type_of(r, pr: Proposal, gen: Generated) -> MigType | None:
    return type_of_ref(r, pr, gen)


class _Encoder:
    def __init__(self, pr: Proposal, gen: Generated):
        self.pr, self.gen = pr, gen
        self.vars: dict = {}       # ref -> (shape Bool, [(lo, hi) | None])
        self.n = 0

    def sym(self, r):
        if isinstance(r, ElemAddr):
            return self.sym(r.elem if r.elem is not None else r.sub)
        if isinstance(r, Addr):
            return self.sym(r.inner)
        if isinstance(r, Proj):
            shape, bounds = self.sym(r.root)
            leaves = type_of(r.root, self.pr, self.gen).leaves()
            sub = [b for l, b in zip(leaves, bounds) if l.path[:len(r.path)] == r.path]
            if len(sub) == len(r.mt.bound_slots()):
                return shape, sub
            return shape, [None] * len(r.mt.bound_slots())      # (should not happen)
        if r not in self.vars:
            t = type_of(r, self.pr, self.gen)
            k = len(self.vars)
            shape = z3.Bool(f"shape{k}")
            bounds = [(z3.Int(f"lo{k}_{j}"), z3.Int(f"hi{k}_{j}")) if c.scalar else None
                      for j, c in enumerate(t.bound_slots())]
            self.vars[r] = (shape, bounds)
        return self.vars[r]

    def fact(self, r):
        """P[r]: r has its proposed (or derived) type."""
        t = type_of(r, self.pr, self.gen)
        shape, bounds = self.sym(r)
        parts = [shape]
        for b, cb in zip(bounds, concrete_bounds(t)):
            if b is not None:
                parts += [b[0] == cb[0], b[1] == cb[1]]
        return z3.And(*parts)

    def constraint(self, c: Constraint):
        self.n += 1
        if c.const is not None and c.rule in ("Lifetime", "Op"):
            # decided by the shapes of the slots it names (the result and the parameter it borrows
            # from; the operands of an operator Rust does not have), so a core names every one
            shapes = [self.sym(r)[0] for r in (c.lhs, c.rhs) + tuple(c.more) if r is not None]
            return z3.Implies(z3.And(*shapes), z3.BoolVal(c.const))
        if c.const is not None:          # Use / Mut / Null: decided by the shape of one type
            r = c.rhs if c.rule == "Null" else c.lhs
            shape, _ = self.sym(r)
            return z3.Implies(shape, z3.BoolVal(c.const))
        tb = type_of(c.rhs, self.pr, self.gen)
        sb, bb = self.sym(c.rhs)
        if isinstance(c.lhs, LitRef):
            return z3.Implies(sb, lit_formula(c.lhs, tb, bb))
        ta = type_of(c.lhs, self.pr, self.gen)
        sa, ba = self.sym(c.lhs)
        return z3.Implies(z3.And(sa, sb), subtype_formula(ta, tb, ba, bb, f"q{self.n}"))


def lit_formula(lit: LitRef, t: MigType, bounds: list):
    """The literal (converted to t's source type) is allowed by t: ∃x′. ⟦t⟧(lit, x′)."""
    if len(t.src) != 1 or len(src_leaves(*t.src[0])) != 1:
        return z3.BoolVal(False)
    x = c_convert(z3.IntVal(lit.value), lit.ctype, t.src[0][1])
    ys = [z3.Int(f"lit!{n}") for n, _ in t.tgt]
    body = Side(t, [x], ys, bounds).holds()
    return z3.Exists(ys, body) if ys else body


def _relevant(c: Constraint):
    """The proposed or derived types a constraint depends on (the roots of projections)."""
    out = []
    for r in (c.lhs, c.rhs) + tuple(getattr(c, "more", ())):
        r = root_of(r)
        if isinstance(r, (Slot, Derived)) and r not in out:
            out.append(r)
    return out


def _solve(enc: _Encoder, hard: list, timeout_ms: int):
    s = z3.Solver()
    s.set("timeout", timeout_ms)
    track = {}
    refs = list(dict.fromkeys(r for c in hard for r in _relevant(c)))
    for i, r in enumerate(refs):
        if r in enc.pr.fixed:
            s.add(enc.fact(r))          # a pinned signature: background, never blamed by a core
            continue
        p = z3.Bool(f"P{i}")
        track[p] = r
        s.add(z3.Implies(p, enc.fact(r)))
    for c in hard:
        h = z3.Bool(c.label)
        track[h] = c
        s.add(z3.Implies(h, enc.constraint(c)))
    return s, track


def _distinct(hard: list) -> list:
    """The hard constraints with one representative per formula: constraints of the same rule and
    function over the same type references (and the same constant verdict) encode the same formula,
    so checking one checks them all. An unrolled body repeats a few flows thousands of times
    (merkle-tree-c's blake2b_compress: 14226 constraints, 591 distinct); the verdict is unchanged,
    and a conflict is reported once instead of once per copy."""
    out = {}
    for c in hard:
        out.setdefault(_key(c), c)
    return list(out.values())


def _key(c: Constraint) -> tuple:
    return (c.rule, c.func, repr(c.lhs), repr(c.rhs), repr(tuple(c.more)), c.const)


def _minimise(s: z3.Solver, core: list) -> list:
    """Deletion-based: drop each label whose removal keeps the rest unsat."""
    core = list(core)
    i = 0
    while i < len(core):
        trial = core[:i] + core[i + 1:]
        if s.check(*trial) == z3.unsat:
            core = trial
        else:
            i += 1
    return core


def witness(c: Constraint, pr: Proposal, gen: Generated):
    if c.rule in ("Use", "Mut", "Own", "Lifetime", "Op"):
        return c.why
    if c.rule == "Null":
        return f"NULL does not fit {type_of(c.rhs, pr, gen).tgt_text}: make it an Option"
    tb = type_of(c.rhs, pr, gen)
    if isinstance(c.lhs, LitRef):
        return {"value": c.lhs.value}
    ta = type_of(c.lhs, pr, gen)
    why = shape_mismatch(ta, tb)
    if why:
        return why
    return counterexample(ta, tb)


def check(pr: Proposal, gen: Generated, timeout_ms: int = 20000) -> CheckResult:
    if pr.errors:
        return CheckResult("invalid")
    enc = _Encoder(pr, gen)
    cores = []
    status = "accepted"
    # one solver for all rounds: every fact and constraint sits behind its own assumption literal;
    # after each core, the core's constraints are simply no longer assumed (no re-encoding)
    s, track = _solve(enc, _distinct(gen.hard), timeout_ms)
    active = list(track)
    while True:
        r = s.check(*active)
        if r == z3.sat:
            break
        if r == z3.unknown:
            status = "unknown"
            break
        labels = _minimise(s, list(s.unsat_core()))
        items = [track[l] for l in labels]
        cons = [x for x in items if isinstance(x, Constraint)]
        facts = [x for x in items if not isinstance(x, Constraint)]
        pinned = []
        if not facts:
            # every proposed type the conflict depends on is pinned (a background fact): name those, so
            # the core still says which types are at fault (paper §3) and a repair can unpin them
            pinned = [r for c in cons for r in _relevant(c) if r in pr.fixed]
            facts = list(dict.fromkeys(pinned))
        core = Core(cons, facts, {c.label: witness(c, pr, gen) for c in cons})
        core.pinned = pinned
        cores.append(core)
        status = "rejected"
        drop = {l for l in labels if isinstance(track[l], Constraint)}
        active = [l for l in active if l not in drop]
        if not cons or not _config().all_cores:
            break
    res = CheckResult(status, cores)
    res.soft = check_soft(pr, gen)
    for c in (gen.hard if _config().as_obligation else ()):
        if c.rule == "Op":
            continue                     # names operand types, not a flow between them
        ta, tb = type_of(c.lhs, pr, gen), type_of(c.rhs, pr, gen)
        if ta is not None and tb is not None and ta.structural and tb.structural:
            res.conversions += [(c, n) for n in compat(ta.tree, tb.tree).notes]
        elif (ta is not None and tb is not None and ta.identity and tb.identity and len(ta.tgt) == 1
              and len(tb.tgt) == 1 and (ta.tgt[0][1].scalar or ta.tgt[0][1].float)
              and (tb.tgt[0][1].scalar or tb.tgt[0][1].float)
              and ta.tgt[0][1].text != tb.tgt[0][1].text):
            # the values fit (the note's semantic subtyping), but rustc needs the conversion
            res.conversions.append((c, f"`{ta.tgt[0][1].text} as {tb.tgt[0][1].text}`"))
    return res


def constraint_verdicts(pr: Proposal, gen: Generated, timeout_ms: int = 5000) -> dict:
    """label -> True / False / None for every hard constraint on its own: whether it holds of the
    proposed (and derived) types it names. A core is a minimal set of these that cannot hold
    together; a constraint can fail without being in any core (the same conflict at another
    statement). None: the solver gave up."""
    enc = _Encoder(pr, gen)
    s, track = _solve(enc, _distinct(gen.hard), timeout_ms)
    lit = {v: k for k, v in track.items() if not isinstance(v, Constraint)}
    out, done = {}, {}
    for c in gen.hard:
        k = _key(c)
        if k not in done:                # a copy of a checked formula has its verdict
            rep = done[k] = c
            assume = [z3.Bool(rep.label)] + [lit[r] for r in _relevant(rep) if r in lit]
            r = s.check(*assume)
            out[rep.label] = True if r == z3.sat else False if r == z3.unsat else None
        out[c.label] = out[done[k].label]
    return out


def check_soft(pr: Proposal, gen: Generated) -> list:
    out = []
    for c in gen.soft:
        if c.rule == "Note":
            out.append(SoftResult(c, True, c.why))
            continue
        if c.rule in ("Nullable", "External", "Overflow"):
            out.append(SoftResult(c, c.const, c.why))
            continue
        if c.rule == "Index":
            fi = c.tyop[1]
            ok = getattr(fi, "text", "usize") == "usize"
            out.append(SoftResult(c, ok, "" if ok else f"{c.why}: Rust indexes with usize (`as usize`)"))
            continue
        op, fy, fz, res = c.tyop
        if c.rule == "Conv":
            frm = getattr(fy, "text", None)
            note = (f"C converts implicitly here; the Rust code needs `{frm} as {res.text}`"
                    if frm is not None and frm != res.text else "")
            tb = type_of(c.rhs, pr, gen) if c.rhs is not None else None
            if tb is not None and subtype_verdict(c.result, tb) is False:
                cx = shape_mismatch(c.result, tb) or counterexample(c.result, tb)
                out.append(SoftResult(c, False, f"{note}, but {c.result} does not fit {tb} ({_fmt_cx(cx)})"))
            else:
                out.append(SoftResult(c, True, note))
            continue
        if res is None:
            ops = ", ".join(str(getattr(a, "text", a)) for a in (fy, fz) if a is not None)
            out.append(SoftResult(c, False, f"Rust has no `{op}` on ({ops})"))
            continue
        tb = type_of(c.rhs, pr, gen) if c.rhs is not None else None
        if tb is None or c.result is None:
            out.append(SoftResult(c, True))
            continue
        v = subtype_verdict(c.result, tb)
        if v is None:
            out.append(SoftResult(c, True, "undecided: the solver could not decide this (non-linear or "
                                           "quantified relation) — check it by hand"))
        elif v:
            out.append(SoftResult(c, True))
        else:
            cx = shape_mismatch(c.result, tb) or counterexample(c.result, tb)
            out.append(SoftResult(c, False, f"the result {c.result} does not fit {tb} ({_fmt_cx(cx)})"))
    return out


def _fmt_cx(cx) -> str:
    if isinstance(cx, str):
        return cx
    if not cx:
        return "no witness"
    return ", ".join(f"{k} = {v}" for k, v in cx.items())

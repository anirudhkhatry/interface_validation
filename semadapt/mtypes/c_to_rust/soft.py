"""The C→Rust side of checking: which slots decide a constant constraint, the witnesses of the
rules that are not flows, the conversions an accepted flow needs in Rust (`as`, `compat` notes),
and the soft constraints (Rust's operators on C's operand types, C's implicit conversions,
indexing with usize, overflow notes)."""
from __future__ import annotations

from ..core import counterexample, register, shape_mismatch, subtype_verdict
from ..smt import SoftResult, type_of
from .rtypes import compat
from ..constraints import Generated, Proposal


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


def decided_by(c):
    """The type references whose shapes decide a constant constraint: all of them (a tuple) for a
    Lifetime (the result and the parameter it borrows from) or an Op (the operands of an operator
    Rust does not have), so a core names every one; else the one type (Use / Mut / Null)."""
    if c.rule in ("Lifetime", "Op"):
        return tuple(r for r in (c.lhs, c.rhs) + tuple(c.more) if r is not None)
    return c.rhs if c.rule == "Null" else c.lhs


def special_witness(c, pr, gen):
    """The witness of a rule that is not a flow between two types: (True, witness), else (False, None)."""
    if c.rule in ("Use", "Mut", "Own", "Lifetime", "Op"):
        return True, c.why
    if c.rule == "Null":
        return True, f"NULL does not fit {type_of(c.rhs, pr, gen).tgt_text}: make it an Option"
    return False, None


def conversions(c, pr, gen) -> list:
    """The conversions the Rust code needs for an accepted flow c."""
    if c.rule == "Op":
        return []                        # names operand types, not a flow between them
    ta, tb = type_of(c.lhs, pr, gen), type_of(c.rhs, pr, gen)
    if ta is not None and tb is not None and ta.structural and tb.structural:
        return list(compat(ta.tree, tb.tree).notes)
    if (ta is not None and tb is not None and ta.identity and tb.identity and len(ta.tgt) == 1
            and len(tb.tgt) == 1 and (ta.tgt[0][1].scalar or ta.tgt[0][1].float)
            and (tb.tgt[0][1].scalar or tb.tgt[0][1].float)
            and ta.tgt[0][1].text != tb.tgt[0][1].text):
        # the values fit (the note's semantic subtyping), but rustc needs the conversion
        return [f"`{ta.tgt[0][1].text} as {tb.tgt[0][1].text}`"]
    return []


register(decided_by=decided_by, special_witness=special_witness, conversions=conversions, check_soft=check_soft)

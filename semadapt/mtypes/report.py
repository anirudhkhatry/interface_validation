"""Steps 5–6 as text: the repair feedback built from the unsat cores, and the report of a check
(cores, soft constraints, conversions, unchecked calls, opaque statements, signatures). The
language's own wording (special rules, signatures, grammar help) comes from `LANG`."""
from __future__ import annotations

import json
import os

from .constraints import SK, Addr, Constraint, Derived, LitRef, NullRef, Proj, Proposal, Slot
from .core import LANG
from .ir import LFunction, render
from .smt import CheckResult, type_of


def _ty(t) -> str:
    return t.tgt_text if t.identity else str(t)


def describe(r, pr: Proposal, gen) -> str:
    t = type_of(r, pr, gen)
    if isinstance(r, LitRef):
        return f"the literal {r.value}"
    if isinstance(r, NullRef):
        return "NULL"
    if isinstance(r, Proj):
        return f"the {r.what} are {_ty(t)}" if r.what.startswith("elements") else f"the {r.what} is {_a(_ty(t))}"
    if isinstance(r, Addr):
        return f"&({_short(r.inner)}) is {_ty(t)}"
    if isinstance(r, Slot) and r.kind == SK.FIELD:
        rust = pr.struct_rust.get(r.func, r.func)
        return f"field {rust}.{r.name} is {_a(_ty(t))}"
    if isinstance(r, Slot):
        if r.kind == SK.PARAM:
            return f"{r.name} is {_a(_ty(t))}"
        if r.kind == SK.RET:
            return f"{r.func}'s result is {_a(_ty(t))}"
        if r.kind == SK.SIG:
            return f"{r.func}'s parameters are {_ty(t)}"
        return f"{r.name} is {_a(_ty(t))}"
    if isinstance(r, Derived):
        return f"`{r.text}` is {_a(_ty(t))}"
    return str(r)


def _short(r) -> str:
    if isinstance(r, Slot):
        return r.name or r.func
    if isinstance(r, Derived):
        return r.text
    if isinstance(r, Proj):
        return r.what
    return "?"


def _a(s: str) -> str:
    if s.startswith(("⟨", "(", "&")):
        return s
    vowel = s[:1] in "aeio" or (s[:1] in "fhlmnrsx" and s[1:2].isdigit())
    return ("an " if vowel else "a ") + s     # "a usize", "an i32", "an f32"


def label(r, pr: Proposal, callee: bool = True) -> str:
    """The note's notation: π1(τin(next)) for a positional parameter seen from a call, Γ(i)
    inside its own function."""
    if isinstance(r, Slot) and r.kind == SK.PARAM and not callee:
        return f"Γ({r.name}) in {r.func}"
    if isinstance(r, Slot) and r.kind == SK.PARAM:
        return f"π{pr.param_order[r.func].index(r.name) + 1}(τin({r.func}))"
    if isinstance(r, Slot) and r.kind == SK.LOCAL:
        return f"Γ({r.name}) in {r.func}"
    if isinstance(r, Slot) and r.kind == SK.FIELD:
        return f"Γ({pr.struct_rust.get(r.func, r.func)}.{r.name})"
    return r.label


def _param_desc(r: Slot, pr: Proposal, gen) -> str:
    t = type_of(r, pr, gen)
    return f"{r.func}'s parameter {r.name} is {_a(_ty(t))}"


def explain(c: Constraint, pr: Proposal, gen, wit) -> str:
    if c.rule in LANG.const_rules:
        return f"In {c.func}, `{c.text}` is inconsistent: {c.why}."
    special = LANG.explain(c, pr, gen)
    if special is not None:
        return special
    lhs = describe(c.lhs, pr, gen)
    ta, tb = type_of(c.lhs, pr, gen), type_of(c.rhs, pr, gen)
    if c.rule == "Call" and isinstance(c.rhs, Slot) and c.rhs.kind == SK.PARAM:
        msg = f"In {c.func}, the call `{c.text}` is inconsistent: {lhs}, but {_param_desc(c.rhs, pr, gen)}."
    elif c.rule == "Return":
        msg = f"In {c.func}, `{c.text}` is inconsistent: {lhs}, but {describe(c.rhs, pr, gen)}."
    else:
        msg = f"In {c.func}, `{c.text}` is inconsistent: {lhs}, but {describe(c.rhs, pr, gen)}."
    if isinstance(wit, dict) and "value" in wit and isinstance(c.lhs, LitRef):
        msg += f" The literal {wit['value']} is outside it."
    elif isinstance(wit, dict) and wit:
        who = {k: (f"`{c.lhs.text}`" if isinstance(c.lhs, Derived) and k.startswith("_t") else
                   f"the result of {c.lhs.func}" if k == SK.RET and isinstance(c.lhs, Slot) else k)
               for k in wit}
        cx = ", ".join(f"{who[k]} = {v}" for k, v in wit.items())
        byte = LANG.value_note(ta, tb, wit)
        if byte:
            msg += f" For instance {cx}: {byte}"
        else:
            msg += (f" For instance {cx}: the {LANG.src_name} type allows it and {_ty(ta)} holds it, "
                    f"but {_ty(tb)} does not.")
    elif isinstance(wit, str):
        msg += f" ({wit})"
    return msg


def _fact_labels(core, pr: Proposal) -> list:
    pinned = getattr(core, "pinned", [])
    return [label(r, pr, any(_root(c.rhs) == r and c.rule == "Call" for c in core.constraints))
            + (" (pinned)" if r in pinned else "") for r in core.facts]


def _root(r):
    from .constraints import root_of
    return root_of(r)


def source_loc(source, line: int) -> str:
    """`file:line` of a line of a `Source` (the concatenated project text)."""
    if not 0 < line <= len(source.origins):
        return ""
    f = source.origins[line - 1]
    return f"{os.path.basename(f)}:{sum(1 for o in source.origins[:line] if o == f)}"


def _place(func, line, source=None) -> str:
    """`func (file.c:12)` — the line in its own file (the checked text concatenates headers and
    sources, so its line numbers are not the file's); `func:line` without a source."""
    if source is not None and getattr(source, "origins", None) and 0 < line <= len(source.origins):
        return f"{func} ({source_loc(source, line)})"
    return f"{func}:{line}"


def core_text(core, pr: Proposal, gen, source=None) -> str:
    lines = ["{ " + ", ".join([c.label for c in core.constraints] +
                              [f"{l} = {_ty(type_of(r, pr, gen))}"
                               for l, r in zip(_fact_labels(core, pr), core.facts)]) + " }"]
    for c in core.constraints:
        rel = (_const_rel(c, pr) if c.rule in LANG.const_rules
               else f"{_side(c.lhs, pr)} <: {_side(c.rhs, pr)}")
        lines.append(f"  {c.label} [{c.rule}] {_place(c.func, c.line, source)}  {c.stmt}   ({rel})")
        lines.append("  " + explain(c, pr, gen, core.witnesses.get(c.label)))
    return "\n".join(lines)


def _const_rel(c: Constraint, pr: Proposal) -> str:
    """`mut(Γ(p))`; an Op names every operand type: `op(Γ(sum), Γ(steps))`."""
    refs = (c.lhs, c.rhs) + tuple(c.more) if c.rule == "Op" else (c.lhs,)
    return f"{c.rule.lower()}({', '.join(_side(r, pr) for r in refs if r is not None)})"


def _side(r, pr: Proposal | None = None) -> str:
    if isinstance(r, Proj):
        return f"{r.what.split(' of ')[0]}({_side(r.root, pr)})"
    if isinstance(r, Addr):
        return f"&{_side(r.inner, pr)}"
    if isinstance(r, NullRef):
        return "NULL"
    if isinstance(r, Slot) and r.kind == SK.FIELD:
        return f"Γ({pr.struct_rust.get(r.func, r.func) if pr else r.func}.{r.name})"
    if isinstance(r, Slot) and r.kind == SK.PARAM and pr is not None:
        return label(r, pr)
    if isinstance(r, Slot):
        return {SK.PARAM: f"Γ({r.name})", SK.RET: f"τout({r.func})", SK.SIG: f"τin({r.func})",
                SK.LOCAL: f"Γ({r.name})"}[r.kind]
    if isinstance(r, Derived):
        return f"Γ({r.name})"
    if isinstance(r, LitRef):
        return str(r.value)
    return "?"


def _tags(lf: LFunction) -> str:
    tags = (["public"] if lf.public else []) + ([] if lf.has_body else ["declared only"])
    return "  [" + ", ".join(tags) + "]" if tags else ""


def invalid_prompt(pr: Proposal, proposal_doc: dict) -> str:
    """The repair feedback for an invalid proposal: its errors (with the relation grammar when a
    relation does not parse) and the previous proposal."""
    out = ["Your proposal is invalid; fix each of these errors:"] + [f"  - {e}" for e in pr.errors]
    help_ = LANG.relation_help(pr.errors)
    if help_:
        out += ["", help_]
    out += ["", "Previous proposal:", json.dumps(proposal_doc, indent=2), "",
            "Answer with the full corrected proposal (same JSON format)."]
    return "\n".join(out)


def _flow_end(r):
    """The slot a flow connects: the value itself or its Some value (not its elements or referent,
    which are a different value)."""
    if isinstance(r, (Slot, Derived)):
        return r
    if isinstance(r, Proj) and isinstance(r.root, (Slot, Derived)) and all(s == "?" for s in r.path):
        return r.root
    return None


def flow_components(gen) -> dict:
    """Slot | Derived -> component id: the slots that hold one C value, connected by the hard
    copies, calls and returns of the program."""
    parent: dict = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for c in gen.hard:
        if c.rule in ("Copy", "Call", "Call'", "Return"):
            a, b = _flow_end(c.lhs), _flow_end(c.rhs)
            if a is not None and b is not None:
                parent[find(a)] = find(b)
    return {x: find(x) for x in parent}


def slot_name(r: Slot, pr: Proposal) -> str:
    if r.kind == SK.FIELD:
        return f"field {pr.struct_rust.get(r.func, r.func)}.{r.name}"
    if r.kind == SK.RET:
        return f"{r.func}'s result"
    if r.kind == SK.SIG:
        return f"{r.func}'s parameters"
    return f"{r.name} in {r.func}"


def representation_groups(res: CheckResult, pr: Proposal, gen, comp: dict | None = None) -> list:
    """The values the conflicts reach whose slots give them different representations: [{family:
    [Slot]}]. Changing one slot of such a value moves the conflict to the next pinned one; the
    repair has to choose one representation for all of them."""
    comp = flow_components(gen) if comp is None else comp
    members: dict = {}
    for x, k in comp.items():
        if isinstance(x, Slot):
            members.setdefault(k, []).append(x)
    groups, seen = [], set()
    for core in res.cores:
        starts = [f for f in core.facts if isinstance(f, (Slot, Derived))] + \
                 [e for c in core.constraints for e in (_flow_end(c.lhs), _flow_end(c.rhs)) if e is not None]
        for s0 in starts:
            k = comp.get(s0)
            if k is None or k in seen:
                continue
            seen.add(k)
            fam: dict = {}
            for m in sorted(members.get(k, []), key=lambda s: (s.func, s.kind, s.name)):
                f = LANG.family(type_of(m, pr, gen))
                if f is not None:
                    fam.setdefault(f, []).append(m)
            if len(fam) >= 2:
                groups.append(fam)
    return groups


def representation_text(groups: list, pr: Proposal, gen, limit: int = 6) -> list:
    if not groups:
        return []
    out = ["Representation choices: each value below flows between these slots (assignments, calls,",
           "returns), but the slots give it different representations. Choose one representation for",
           "all of its slots; changing one slot at a time only moves the conflict to the next one."]
    for i, fam in enumerate(groups, 1):
        out.append(f"  Value {i}:")
        for f, ms in sorted(fam.items(), key=lambda x: -len(x[1])):
            shown = ", ".join(f"{slot_name(m, pr)} ({_ty(type_of(m, pr, gen))})" for m in ms[:limit])
            more = f", and {len(ms) - limit} more" if len(ms) > limit else ""
            out.append(f"    {f}: {shown}{more}")
        hint = LANG.representation_hint(set(fam))
        if hint:
            out.append(hint)
    return out


def repair_prompt(res: CheckResult, pr: Proposal, gen, proposal_doc: dict) -> str:
    out = ["Your proposal is inconsistent. Each conflict names the constraints and the proposed",
           "types that cannot hold together; change at least one proposed type in each.", ""]
    seen = []
    for core in res.cores:
        msgs = [explain(c, pr, gen, core.witnesses.get(c.label)) for c in core.constraints]
        if msgs in seen:
            continue
        seen.append(msgs)
        out.append(f"Conflict {len(seen)}:")
        out += ["  " + m for m in msgs]
    rep = representation_text(representation_groups(res, pr, gen), pr, gen)
    if rep:
        out += [""] + rep
    out += ["", "Previous proposal:", json.dumps(proposal_doc, indent=2), "",
            "Answer with the full corrected proposal (same JSON format)."]
    return "\n".join(out)


# ------------------------------------------------------------------ full report


def report(funcs: dict, pr: Proposal, gen, res: CheckResult, stubs: bool = False, source=None) -> tuple[str, dict]:
    """The human-readable report and its JSON form."""
    out, js = [], {"status": res.status, "public": [f for f, lf in funcs.items() if lf.public],
                   "declared_only": [f for f, lf in funcs.items() if not lf.has_body]}
    if pr.errors:
        out.append("INVALID proposal:")
        out += [f"  - {e}" for e in pr.errors]
        js["errors"] = pr.errors
    for w in pr.warnings:
        out.append(f"warning: {w}")
    if pr.unsafe:
        out.append(LANG.unsafe_title)
        out += [f"  - {u}" for u in pr.unsafe]
    js["unsafe"] = pr.unsafe
    js["warnings"] = pr.warnings
    if res.status == "invalid":
        return "\n".join(["Result: INVALID"] + out), js
    violated = sum(not x.ok for x in res.soft)
    head = [f"Result: {res.status.upper()}" + (f" ({len(res.cores)} conflicts)" if res.cores else "")
            + (f", {violated} soft violations" if violated else "")]
    out = head + out
    js["cores"] = []
    seen_msgs: dict = {}
    for i, core in enumerate(res.cores, 1):
        key = tuple(explain(c, pr, gen, core.witnesses.get(c.label)) for c in core.constraints)
        if key in seen_msgs:                      # the same conflict at another statement
            seen_msgs[key] += 1
        else:
            seen_msgs[key] = 1
            out.append(f"Core {i}: " + core_text(core, pr, gen, source))
        js["cores"].append({"constraints": [c.label for c in core.constraints],
                            "facts": _fact_labels(core, pr),
                            "messages": [explain(c, pr, gen, core.witnesses.get(c.label)) for c in core.constraints]})
    repeats = sum(n - 1 for n in seen_msgs.values())
    if repeats:
        out.append(f"({repeats} more conflicts repeat a message above)")
    shown = [x for x in res.soft if not x.ok or x.why]
    out.append(f"Soft constraints ({len(res.soft)}; {sum(not x.ok for x in res.soft)} violated, "
               f"{sum(x.ok and bool(x.why) for x in res.soft)} notes, the rest hold):")
    js["soft"] = []
    for x in res.soft:
        c = x.constraint
        js["soft"].append({"label": c.label, "func": c.func, "stmt": c.stmt, "ok": x.ok, "why": x.why})
    for x in shown:
        c = x.constraint
        mark = "VIOLATED" if not x.ok else "note"
        out.append(f"  {c.label:4} {mark:8} {_place(c.func, c.line, source)} `{c.text}`  — {x.why}")
    if res.conversions:
        out.append(LANG.conversions_title)
        seen_c = set()
        for c, n in res.conversions:
            if (c.func, c.line, n) not in seen_c:
                seen_c.add((c.func, c.line, n))
                out.append(f"  {_place(c.func, c.line, source)} `{c.text}`: {n}")
    if gen.unchecked:
        out.append("Unchecked calls:")
        out += [f"  {u.func}:{u.line} `{u.text}`: {u.why}" for u in gen.unchecked]
    js["unchecked"] = [vars(u) for u in gen.unchecked]
    if gen.opaque:
        out.append("Statements the types cannot see:")
        out += [f"  {f}:{s.line} {s.reason}: `{s.text}`" for f, s in gen.opaque]
    js["opaque"] = [{"func": f, "line": s.line, "reason": s.reason, "text": s.text} for f, s in gen.opaque]
    out.append(f"Hard constraints ({len(gen.hard)}):")
    for c in gen.hard:
        rel = (_const_rel(c, pr) if c.rule in LANG.const_rules
               else f"{_side(c.lhs, pr)} <: {_side(c.rhs, pr)}")
        out.append(f"  {c.label:4} {c.rule:7} {c.func}: {c.stmt:24} {rel}")
    if res.status == "accepted":
        names = [f for f in funcs if f in pr.positional]
        sigs = [LANG.signature(f, funcs[f], pr) for f in names]
        out.append("Signatures:")
        out += [("  pub " if funcs[f].public else "  ") + s for f, s in zip(names, sigs)]
        js["signatures"] = sigs
        js["obligations"] = [f"{s.constraint.func}:{s.constraint.line} `{s.constraint.text}`: {s.why}"
                             for s in res.soft if not s.ok or (s.constraint.rule in ("Conv", "Note") and s.why)]
        js["obligations"] += [f"{_place(c.func, c.line, source)} `{c.text}`: {n}" for c, n in res.conversions]
        if stubs:
            errs = LANG.compile_stubs(sigs)
            out.append(f"{LANG.stubs_label}: " + ("compile" if not errs else "FAIL\n    " + "\n    ".join(errs)))
            js[LANG.stubs_key] = errs
    return "\n".join(out), js


def lowered_text(funcs: dict) -> str:
    out = []
    for f, lf in funcs.items():
        out.append(f"{f}({', '.join(n for n, _ in lf.params)}){_tags(lf)}   relevant locals: "
                   f"{', '.join(sorted(lf.relevant)) or '-'}")
        out.append(render(lf.body))
    return "\n".join(out)

"""The structured record of one check (`round<k>.check.json` of eval/mtypes_llm/run.py): what was
proposed, every constraint the C generated with its verdict, the cores, the refinement layer's
verification conditions, and the checker version — the text report as data.

    check_record(funcs, doc, res, pr, gen) -> dict
    checker_version() -> {"commit", "dirty", "hash"}
"""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from .report import _side, _ty, explain, label, representation_groups, slot_name
from .rules import Derived, LitRef, NullRef, Slot, root_of
from .smt import constraint_verdicts, type_of, witness

PKG = Path(__file__).resolve().parent


def checker_version() -> dict:
    """The git commit, whether the checker's files differ from it, and a hash of their contents
    (semadapt/mtypes/*.py): two runs with the same hash ran the same checker."""
    h = hashlib.sha256()
    for p in sorted(PKG.glob("*.py")):
        h.update(p.name.encode() + b"\0" + p.read_bytes())

    def git(*a):
        r = subprocess.run(["git", *a], cwd=PKG, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
    return {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", str(PKG))),
            "hash": h.hexdigest()[:16]}


def _ref(r, pr, gen) -> dict | None:
    """A side of a constraint: what it is, the slot it belongs to, and its type."""
    if r is None:
        return None
    t = type_of(r, pr, gen) if not isinstance(r, (LitRef, NullRef)) else None
    root = root_of(r)
    d = {"text": _side(r, pr), "type": _ty(t) if t is not None else None}
    if isinstance(r, LitRef):
        d["literal"] = r.value
    if isinstance(root, Slot):
        d["slot"] = _slot_id(root)
    elif isinstance(root, Derived):
        d["derived"] = {"function": root.func, "name": root.name, "c": root.text}
    return d


def _slot_id(s: Slot) -> dict:
    return {"function" if s.kind != "field" else "struct": s.func, "kind": s.kind, "name": s.name}


def check_record(funcs: dict, doc: dict, res, pr, gen, verdicts: bool = True, source=None) -> dict:
    def loc(line):
        """file:line in the original sources (`line` is in the checked text, headers and sources
        concatenated)."""
        if source is not None and getattr(source, "origins", None) and 0 < line <= len(source.origins):
            from .refine import source_loc
            return source_loc(source, line)
        return None
    in_core = {c.label: i for i, core in enumerate(res.cores, 1) for c in core.constraints}
    holds = constraint_verdicts(pr, gen) if verdicts and gen.hard and not pr.errors else {}
    proposal = []
    for s, t in sorted(pr.types.items(), key=lambda x: (x[0].func, x[0].kind, x[0].name)):
        proposal.append({**_slot_id(s), "label": label(s, pr, False), "name_text": slot_name(s, pr),
                         "type": _ty(t), "pinned": s in pr.fixed})
    constraints = []
    for c in gen.hard:
        v = holds.get(c.label)
        constraints.append({
            "label": c.label, "hard": True, "rule": c.rule, "function": c.func, "loc": loc(c.line), "line": c.line,
            "c": c.text, "lowered": c.stmt, "what": c.what or None,
            "lhs": _ref(c.lhs, pr, gen), "rhs": _ref(c.rhs, pr, gen),
            "status": ("in_core" if c.label in in_core else "violated" if v is False
                       else "undecided" if v is None and holds else "ok"),
            "core": in_core.get(c.label),
            "explanation": explain(c, pr, gen, witness(c, pr, gen)) if v is False or c.label in in_core else None})
    soft = {id(x.constraint): x for x in res.soft}
    for c in gen.soft:
        r = soft.get(id(c))
        constraints.append({
            "label": c.label, "hard": False, "rule": c.rule, "function": c.func, "loc": loc(c.line), "line": c.line,
            "c": c.text, "lowered": c.stmt, "lhs": _ref(c.lhs, pr, gen), "rhs": _ref(c.rhs, pr, gen),
            "status": "note" if c.rule == "Note" else "ok" if r is None or r.ok else "violated",
            "explanation": (r.why if r is not None else c.why) or None})
    cores = [{"core": i, "constraints": [c.label for c in core.constraints],
              "facts": [{"label": label(r, pr, any(root_of(c.rhs) == r and c.rule == "Call" for c in core.constraints)),
                         "type": _ty(type_of(r, pr, gen)), "pinned": r in core.pinned,
                         **({"slot": _slot_id(r)} if isinstance(r, Slot) else {})} for r in core.facts],
              "witnesses": {k: v for k, v in core.witnesses.items()},
              "explanations": [explain(c, pr, gen, core.witnesses.get(c.label)) for c in core.constraints]}
             for i, core in enumerate(res.cores, 1)]
    rep = [{fam: [slot_name(m, pr) for m in ms] for fam, ms in g.items()}
           for g in representation_groups(res, pr, gen)] if res.cores else []
    rf = res.refine
    refinement = None if rf is None else {
        "relations": [{"label": l, "owner": o, "relation": t} for l, o, t in rf.relations],
        "vcs": rf.stats,
        "conflicts": [{"label": c.label, "vc": c.vc, "function": c.function, "line": c.line, "loc": c.loc,
                       "c": c.text, "relations": [l for l, _, _ in c.relations], "message": c.message,
                       "counterexample": c.counterexample} for c in rf.conflicts],
        "unsupported": list(rf.unsupported), "notes": list(rf.notes)}
    n_hard = len(gen.hard)
    return {
        "checker": checker_version(),
        "status": res.status,
        "summary": {"slots": len(proposal), "hard": n_hard, "soft": len(gen.soft),
                    "hard_violated": sum(1 for c in constraints if c["hard"] and c["status"] in ("violated", "in_core")),
                    "hard_in_core": len(in_core), "cores": len(res.cores),
                    "soft_violated": sum(1 for c in constraints if not c["hard"] and c["status"] == "violated"),
                    "errors": len(pr.errors), "unchecked": len(gen.unchecked), "opaque": len(gen.opaque),
                    "refinement_conflicts": len(rf.conflicts) if rf is not None else 0},
        "errors": list(pr.errors),
        "unsafe": list(pr.unsafe),
        "proposal": proposal,
        "constraints": constraints,
        "cores": cores,
        "representation_groups": rep,
        "refinement": refinement,
        "unchecked": [{"function": u.func, "loc": loc(u.line), "line": u.line, "c": u.text, "why": u.why} for u in gen.unchecked],
        "opaque": [{"function": f, "line": getattr(s, "line", 0), "c": getattr(s, "text", str(s))}
                   for f, s in gen.opaque],
    }

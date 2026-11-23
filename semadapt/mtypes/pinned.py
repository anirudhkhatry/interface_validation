"""Fixed interfaces (status item B10): the CRUST-bench target signatures in a project's
`rust_interface/` (matched to the C functions by `fixed.match_c_functions`) as proposal entries
that are *pinned*: checked like any proposal, but asserted as background facts, so a conflict core
only ever names the slots the LLM is free to change.

A matched Rust function becomes a positional entry when every C parameter is covered: a receiver
(`&self`, `&mut self`, `self`) types the C struct pointer it stands for, a Rust slice covering
(pointer, length) types the pointer and makes the length `{"len_of": pointer}`, any other Rust
parameter types its single C parameter; `Self` is replaced by the impl type. Matches the format
cannot express (out-parameters returned by Rust, several C parameters folded into one non-slice
value, low-confidence matches) are reported and left to the LLM.
"""
from __future__ import annotations

import re
from pathlib import Path

from ..types import CInt, CVoid

_SEQ = re.compile(r"^(&\s*(mut\s+)?\[|&\s*(mut\s+)?str\b|Vec<|String\b|Option<\s*&\s*(mut\s+)?\[)")


def _self(text: str, impl: str | None) -> str:
    return re.sub(r"\bSelf\b", impl, text) if impl else text


def pinned_entries(project_dir: str | Path, funcs: dict) -> tuple[dict, list]:
    """({C function: proposal entry}, [note]) for the C functions whose Rust signature is fixed."""
    from .fixed import match_c_functions
    m = match_c_functions(project_dir, funcs)
    rust = m["rust"]["functions"]
    out, notes = {}, []
    for c, cm in m["c_functions"].items():
        if cm.rust is None or c not in funcs:
            continue
        lf = funcs[c]
        if cm.confidence not in ("high", "medium"):
            notes.append(f"{c}: {cm.rust} matched with low confidence; not pinned")
            continue
        if cm.shape not in ("positional", "reordered", "regrouped"):
            notes.append(f"{c}: {cm.rust} has shape {cm.shape} (e.g. an out-parameter returned); not pinned")
            continue
        rf = rust[cm.rust]
        rparams = dict(rf.params)
        ctypes = dict(lf.params)
        params, ok = {}, True
        for rp, cps in cm.params:
            if rp == "self":
                recv = {"&self": "&{}", "&mut self": "&mut {}", "self": "{}", "mut self": "{}"}.get(rf.receiver)
                if recv is None or not cps or not rf.impl_type:
                    ok = False
                    break
                params[cps[0]] = recv.format(rf.impl_type)
                continue
            t = _self(rparams.get(rp, ""), rf.impl_type)
            if len(cps) == 1:
                params[cps[0]] = t
            elif len(cps) == 2 and _SEQ.match(t.strip()) and isinstance(ctypes.get(cps[1]), CInt):
                params[cps[0]] = t
                params[cps[1]] = {"len_of": cps[0]}
            else:
                ok = False
                break
        if not ok or set(params) != set(ctypes):
            notes.append(f"{c}: {cm.rust}: parameters {cm.params} do not cover the C parameters one by one; not pinned")
            continue
        entry = {"params": params}
        ret = _self(rf.ret, rf.impl_type)
        if not isinstance(lf.ret, CVoid):
            if ret == "()":
                notes.append(f"{c}: C returns {lf.ret} but {cm.rust} returns (); not pinned")
                continue
            entry["ret"] = ret
        elif ret != "()":
            notes.append(f"{c}: C returns void but {cm.rust} returns {ret}; not pinned")
            continue
        entry["rust"] = rf.raw
        out[c] = entry
    return out, notes


def pin(doc: dict, entries: dict) -> tuple[dict, list]:
    """The proposal with the pinned signatures in place of the proposal's own (locals are kept);
    [message] for every pinned function where the proposal disagreed."""
    doc = {**doc, "functions": {k: dict(v) for k, v in doc.get("functions", {}).items()}}
    msgs = []
    for c, e in entries.items():
        cur = doc["functions"].setdefault(c, {})
        if "params" in cur and cur["params"] != e["params"] or "ret" in cur and cur.get("ret") != e.get("ret"):
            msgs.append(f"{c}: the proposal's signature differs from the fixed interface `{e['rust']}`; "
                        f"the fixed one is used")
        cur.pop("signature", None)
        cur["params"] = dict(e["params"])
        if "ret" in e:
            cur["ret"] = e["ret"]
        cur["pinned"] = True
    return doc, msgs

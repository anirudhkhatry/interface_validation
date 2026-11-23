"""CBMC results -> concrete inputs, in the shape of `checks.Finding.counterexample`.

The harness reports every input value through `__CPROVER_input(id, value)` (harness.py): scalars
`x.n`, pointer blocks `x.p#null`, `x.p#len`, `x.p[i]`, struct fields `x.s.f`, and target values
(`beta1.ret...`, `alpha.a...`) the same way. In cover mode CBMC lists them per test (`--show-test-suite`),
in assertion mode as `input` steps of the trace. `describe` rebuilds, per input copy, what
`checks.Side.describe` gives for the z3 back end: {param: int | "NULL" | [elements] | {field: ...}}.
"""
from __future__ import annotations

from ..types import CInt, CPtr, CStruct
from .harness import RECORD_MAX


def decode(value) -> int | None:
    """Integer of a CBMC JSON value (the harness casts every input to int64_t / uint64_t)."""
    if not isinstance(value, dict):
        return None
    b = value.get("binary")
    if b:
        v = int(b, 2)
        t = value.get("type", "")
        if (t.startswith("int") or "signed" in t and "unsigned" not in t or t in ("long", "long int")) \
                and v >= 1 << (len(b) - 1):
            v -= 1 << len(b)
        return v
    d = value.get("data")
    if isinstance(d, bool):
        return int(d)
    if isinstance(d, str):
        s = d.rstrip("ulUL")
        try:
            return int(s, 0)
        except ValueError:
            return {"TRUE": 1, "FALSE": 0}.get(d)
    return None


def values_from_test(test: dict) -> dict:
    return {i: decode(v) for i, v in test.get("inputs", [])}


def values_from_trace(trace: list) -> dict:
    out = {}
    for st in trace or []:
        if st.get("stepType") == "input":
            vals = st.get("values") or []
            if vals:
                out[st.get("inputID")] = decode(vals[0])
    return out


def _elems(vals: dict, rid: str, n: int) -> list:
    return [vals.get(f"{rid}[{i}]", "?") for i in range(n)]


def describe_value(vals: dict, rid: str, t) -> object:
    """Concrete value of a C input of type t reported under id `rid`."""
    if isinstance(t, CInt):
        return vals.get(rid, "?")
    if isinstance(t, CStruct):
        return {f: describe_value(vals, f"{rid}.{f}", ft) for f, ft in t.fields}
    if isinstance(t, CPtr):
        if vals.get(f"{rid}#null"):
            return "NULL"
        n = vals.get(f"{rid}#len")
        if n is None:
            return "?"
        if isinstance(t.elem, CStruct):
            return [describe_value(vals, f"{rid}[{i}]", t.elem) for i in range(n)]
        return _elems(vals, rid, n)
    return "?"


def text_of(xs) -> str | None:
    """A byte sequence as text, when it is printable (C strings in counterexamples)."""
    if not isinstance(xs, list) or not xs or not all(isinstance(c, int) for c in xs):
        return None
    if 0 in xs:                       # a C string: the bytes before its NUL
        xs = xs[:xs.index(0)]
    if all(32 <= (c % 256) < 127 for c in xs):
        return "".join(chr(c % 256) for c in xs)
    return None


def describe(vals: dict, copies: dict) -> dict:
    """{copy prefix: {param: value}} for every input copy of the harness."""
    out = {}
    for prefix, (fname, params) in copies.items():
        d = {}
        for name, t in params:
            if not any(k == f"{prefix}.{name}" or k.startswith((f"{prefix}.{name}.", f"{prefix}.{name}#",
                                                                    f"{prefix}.{name}["))
                       for k in vals):
                continue          # a parameter the harness did not generate (e.g. the edge's value)
            d[name] = describe_value(vals, f"{prefix}.{name}", t)
            if isinstance(t, CPtr) and isinstance(t.elem, CInt) and t.elem.bits == 8:
                s = text_of(d[name])
                if s is not None:
                    d[f"{name} (as text)"] = s
        out[prefix] = d
    return out


def collect(vals: dict, rid: str):
    """A recorded target value (harness.record_value) as a Python value."""
    if f"{rid}#len" in vals:
        n = vals[f"{rid}#len"] or 0
        xs = _elems(vals, rid, min(n, RECORD_MAX))
        return xs + (["..."] if n > RECORD_MAX else [])
    if f"{rid}#some" in vals:
        if not vals[f"{rid}#some"]:
            return "None"
        return {"Some": collect(vals, f"{rid}.val")}
    if f"{rid}#ok" in vals:
        return {"Ok": collect(vals, f"{rid}.okv")} if vals[f"{rid}#ok"] else {"Err": collect(vals, f"{rid}.errv")}
    if rid in vals:
        return vals[rid]
    kids = {}
    for k in vals:
        if k.startswith(rid + "."):
            head = k[len(rid) + 1:].split(".")[0].split("#")[0].split("[")[0]
            kids.setdefault(head, None)
    if not kids:
        return "?"
    return {h: collect(vals, f"{rid}.{h}") for h in kids}

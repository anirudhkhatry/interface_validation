"""Checks A–E on the CBMC back end (docs/cbmc_backend_plan.md, W1-core and W2-checks).

    run_checks_cbmc(project, state, which="ABCDE") -> [checks.Finding]

Same findings, statuses and state updates as `checks.run_checks`, with the C semantics decided by
CBMC on harnesses built from the contracts (harness.py) instead of the cfront interpreter:

  A   per function: contract parses / type-checks / respects the prescribed interface (shared with
      the z3 back end), non-vacuity (a defined execution admitted by D within the bound), alpha reads
      only valid memory, D excludes undefined behaviour of the C, beta reads only valid memory, the
      obligations hold; per data-flow edge: identity (direct composition); per argument edge: the
      structural mutability rule (shared).
  B   realizability with two copies.
  C   adapter existence (two producer runs, shared consumer inputs; harness_cde.harness_pairs).
  D   entry points (two runs, `checks._obs_eq` with the saved-state rule) and cuts of entry points /
      clients (the cut call site routed through a wrapper performing another transition of the callee);
      decoders: inconclusive.
  E   conversions on flow sites (eq. 2 for all candidate conversions of a site in one harness, eq. 3,
      fan-in), with `conversions._e_site`'s decision order (docs/milestones/CBMC_cde.md).

Verdicts: a covered goal (cover mode) on a C free of undefined behaviour within the bound (the
assertion run of the same harness), or a failed undefined-behaviour property, is a counterexample
on the real C (`ok=False`, inputs from the CBMC test / trace). A pass is `exhaustive` (certified)
only when the unwinding assertions of the same harness hold *and* no input is cut by the size bound
N (every pointer parameter is a single location, `ValidRegion(p, 1)`, and no struct carries
pointers: the z3 back end's rule); otherwise it is bounded (validated). Translation gaps, CBMC
errors and timeouts are inconclusive, never refutations.
"""
from __future__ import annotations

import json
from dataclasses import asdict

from .. import checks, dsl
from ..cfront import has_pointer_fields
from ..checks import Finding
from ..types import CPtr, CStruct, compatible, strip_ref
from . import harness as H
from . import contracts as _proofs
from . import runner, trace
from .translate import TranslationGap

# harness generation failing on an unexpected term / C type shape: a gap, never a verdict
GAPS = (TranslationGap, TypeError, KeyError, ValueError, AttributeError, IndexError)

HARNESS_FILES = ("harness.c", "spec_helpers.h", "spec_helpers_min.h", "sa_rt.h", "sa_builtins.h")


def options(project) -> dict:
    o = dict(project.cbmc or {})
    # `--unwind k` lets a loop run k - 1 times; the z3 back end explores N + 2 iterations (loop_cap)
    return {"unwind": max(int(o.get("unwind", project.N + 3)), project.N + 3),
            # bytes a memcpy / memmove may copy (sa_builtins.h's byte loops)
            "mem_unwind": int(o.get("mem_unwind", 8 * (project.N + 3))),
            "timeout": float(o.get("timeout", 120)),
            "malloc_may_fail": bool(o.get("malloc_may_fail", False))}


def _run(cx, h: H.Harness, **kw):
    """Run CBMC once per distinct harness and options (cached on the project)."""
    o = options(cx.project)
    key = (h.source, h.mode, json.dumps(kw, sort_keys=True), json.dumps(o, sort_keys=True))
    cache = cx.project.__dict__.setdefault("_cbmc_runs", {})
    if key not in cache:
        cache[key] = runner.run(h.source, unwind=o["unwind"], timeout=o["timeout"], mode=h.mode,
                                malloc_may_fail=o["malloc_may_fail"],
                                include_dirs=[*H.include_dirs(cx.project), *getattr(h, "include_dirs", ())],
                                mem_unwind=o["mem_unwind"], **kw)
    return cache[key]


def _bounds_note(cx) -> str:
    o = options(cx.project)
    return f"CBMC, blocks <= {cx.N} elements, unwind {o['unwind']}"


def _inputs_complete(cx, fname: str) -> bool:
    """No input of `fname` is cut by the size bound (the z3 back end's `Context.exhaustive` rule
    without its loop-freeness part, which the unwinding assertions replace)."""
    m = cx.contracts.get(fname)
    for p, t in cx.prog[fname].params:
        if isinstance(t, CPtr):
            if has_pointer_fields(t.elem) or not checks._scalar_location(m, p):
                return False
        elif isinstance(t, CStruct) and has_pointer_fields(t):
            return False
    return True


def _unwinding_ok(res) -> bool:
    return res.status in ("pass", "fail") and all(
        p["status"] == "SUCCESS" for p in res.properties if ".unwind." in (p["id"] or ""))


def _exhaustive_note(cx, ra, fnames) -> tuple:
    """(exhaustive?, detail) of a pass: unwinding assertions (run `ra`) and the input-size bound."""
    unw = _unwinding_ok(ra)
    complete = all(_inputs_complete(cx, f) for f in fnames)
    note = f"{_bounds_note(cx)}; " + ("unwinding assertions hold" if unw else
                                      "loops cut by the unwind bound" if ra.status in ("pass", "fail") else
                                      f"unwinding not decided ({ra.status})")
    if not complete:
        note += "; inputs bounded by N"
    if not (unw and complete):
        note += ": bounded only"
    return unw and complete, note


def _c_ub(ra):
    """The first undefined-behaviour property of the C that fails in an assertion run, or None."""
    for p in ra.properties:
        if p["status"] == "FAILURE" and ".unwind." not in (p["id"] or "") and not _harness_property(p):
            return p
    return None


def _defined_rerun(cx, h, rc, ra, key):
    """A goal covered while the C has undefined behaviour on some input (the gate below): re-run the
    cover harness with CBMC's undefined-behaviour checks, which `--cover` turns into assumptions, so
    the goals range over defined executions only (the z3 back end's `ret` outcomes). Slow on some
    harnesses (measured > 100x), hence only here. Returns the run to use (W2-diff, libm17 `div16` B)."""
    g, _ = _goal(h, rc, key)
    if g is None or ra.status not in ("pass", "fail") or _c_ub(ra) is None:
        return rc
    rd = _run(cx, h, ub=True)
    if rd.status not in ("pass", "fail"):
        return rc
    rd.__dict__["defined_only"] = True
    return rd


def _ub_gate(check, subject, ob, ra, deps, rc=None) -> Finding | None:
    """Cover runs do not exclude undefined behaviour (as assumptions it makes CBMC blow up: measured
    > 100x slower); a covered goal is a counterexample on a *defined* execution only if the assertion
    run of the same harness finds no undefined behaviour of the C at all (within the same bound)."""
    if rc is not None and rc.__dict__.get("defined_only"):
        return None
    if ra.status not in ("pass", "fail"):
        return _failed_run(check, subject, ob, ra, deps)
    p = _c_ub(ra)
    if p is not None:
        return _inconclusive(check, subject, ob, f"CBMC found a violation, but the C has undefined behaviour on "
                             f"some input admitted by requires ({p['description']} in {p['function']}): the "
                             "violating execution may run through it (check A reports the undefined behaviour)",
                             deps)
    return None


def _no_body(ra) -> list:
    """Functions without a body that an execution of the harness calls: CBMC gives them an arbitrary
    result and no effect, which is neither an over- nor an under-approximation of the real call."""
    return sorted({(p["id"] or "").split(".no-body.", 1)[1] for p in ra.properties
                   if ".no-body." in (p["id"] or "") and p["status"] == "FAILURE"})


def _no_body_finding(check, subject, ob, names, deps) -> Finding:
    return _inconclusive(check, subject, ob, f"the C calls {', '.join(names)}, which has no body (CBMC would "
                         "give it an arbitrary result and no effect): undecided", deps)


def _harness_property(p) -> bool:
    """A property of the harness itself (or a CBMC model limit such as malloc's maximum size), not
    undefined behaviour of the C program."""
    f = p.get("file") or ""
    if p.get("function") in ("memcpy", "memmove"):      # sa_builtins.h's models: the C's own calls
        return False
    return any(f.endswith(x) for x in HARNESS_FILES) or p.get("function") == "main" or \
        (p.get("id") or "").startswith("malloc.") or ".no-body." in (p.get("id") or "")


def _gap(e) -> str:
    return str(e) if isinstance(e, TranslationGap) else f"generation failed ({type(e).__name__}: {e})"


def _inconclusive(check, subject, ob, detail, deps, timed_out=False) -> Finding:
    return Finding(check, subject, True, ob, detail, affected=list(deps), timed_out=timed_out,
                   unsupported=not timed_out)


def _failed_run(check, subject, ob, res, deps) -> Finding:
    if res.status == "timeout":
        return _inconclusive(check, subject, ob, f"{res.message} ({_short(res.command)})", deps, timed_out=True)
    return _inconclusive(check, subject, ob, f"CBMC could not check the harness: {res.message[:600]}", deps)


def _short(cmd: str) -> str:
    return " ".join(w for w in cmd.split() if not w.startswith("/"))


def _goal(h: H.Harness, res, key: str):
    """(satisfied?, input values) of the first goal with this key (prefix match for 'obl:')."""
    for g in h.goals:
        if g.key == key and res.goals.get(g.line) == "satisfied":
            for t in res.tests:
                if g.line in t["goals"]:
                    return g, trace.values_from_test(t)
            return g, {}
    return None, None


def _reached(h, res, key) -> bool:
    return any(g.key == key and res.goals.get(g.line) == "satisfied" for g in h.goals)


# ------------------------------------------------------------------ check A


def check_a(cx) -> list[Finding]:
    out = []
    for name in cx.project.functions:
        if name in cx.errors:
            out.append(Finding("A", name, False, "contract is well-formed", cx.errors[name], affected=[name]))
            continue
        fixed = cx.project.fixed_interfaces.get(name)
        if fixed is not None:
            from ..syntax import parse_signature, print_signature
            want = parse_signature(fixed, cx.structs)
            if print_signature(want) != print_signature(cx.sigs[name]):
                out.append(Finding("A", name, False, "target signature respects the prescribed interface",
                                   f"prescribed `{fixed}`, proposed `{print_signature(cx.sigs[name])}`",
                                   affected=[name]))
                continue
        try:
            dsl.typecheck_adapter(cx.contracts[name], cx.prog[name].sig, cx.sigs[name], cx.structs)
            out.append(Finding("A", name, True, "contract type-checks against its target signature",
                               exhaustive=True))
        except dsl.AdapterTypeError as e:
            out.append(Finding("A", name, False, "contract type-checks against its target signature",
                               str(e), affected=[name]))
            continue
        # W2-proof: a bounded pass becomes exhaustive with a fixed-trip-count unwinding or a proof
        # with CBMC contracts (contracts.py); otherwise it stays bounded
        out += _proofs.upgrade_a(cx, name, _a_function(cx, name), lambda name=name: _a_function(cx, name))
    for e in cx.project.edges:
        out.append(_edge_requirement(cx, e))
    for e in cx.project.arg_edges:
        f = checks._arg_mutability(cx, e)
        if f is not None:
            out.append(f)
    return out


def _post_correspondence(cx, name) -> Finding | None:
    """checks._a_semantic's structural rule: beta.post of a `&mut` parameter reads Post(...) of the
    C memory behind it."""
    m = cx.contracts[name]
    for rp, t in m.gamma_post.items():
        mapped = {v for v in dsl.free_vars(m.alpha.get(rp)) if isinstance(cx.prog[name].sig.ptype(v), CPtr)}
        posted = set()
        for sub in dsl.subterms(t):
            if isinstance(sub, dsl.Post):
                posted |= dsl.free_vars(sub.e)
        if mapped and not mapped & posted:
            return Finding("A", name, False, f"beta.post.{rp} describes the post-state of {sorted(mapped)}",
                           f"`{dsl.pretty(t)}` does not read Post(...) of the C memory behind alpha.{rp}",
                           affected=[name])
    return None


def _a_function(cx, name: str) -> list[Finding]:
    ob_nv = "requires admits at least one defined execution (non-vacuity)"
    ob = "alpha/beta read only valid memory; obligations hold"
    f = _post_correspondence(cx, name)
    if f is not None:
        return [Finding("A", name, True, ob_nv, "(not checked: the contract is ill-formed)"), f]
    try:
        hc = H.harness_a(cx.project, cx, name, "cover")
        ha = H.harness_a(cx.project, cx, name, "assert")
    except GAPS as e:
        return [_inconclusive("A", name, ob_nv, f"CBMC harness: {_gap(e)}", [name]),
                _inconclusive("A", name, ob, f"CBMC harness: {_gap(e)}", [name])]
    rc = _run(cx, hc, ub=False)
    if rc.status not in ("pass", "fail"):
        return [_failed_run("A", name, ob_nv, rc, [name]), _failed_run("A", name, ob, rc, [name])]
    ra = _run(cx, ha, ub=True, unwinding_assertions=True)
    # non-vacuity
    if _reached(hc, rc, "reach"):
        nv = Finding("A", name, True, ob_nv, exhaustive=True)
    elif _reached(hc, rc, "reach_pre"):
        nv = Finding("A", name, True, ob_nv, f"requires admits inputs within the bound, but no execution "
                     f"of {name} completes within it ({_bounds_note(cx)}): the bounded checks are empty",
                     vacuous_bound=True)
    else:
        nv = Finding("A", name, True, ob_nv, f"no input within the bound satisfies requires ({_bounds_note(cx)}); "
                     "the CBMC back end does not decide unbounded vacuity", vacuous_bound=True)
    out = [nv]
    copies = hc.copies
    g, vals = _goal(hc, rc, "alpha")
    if g is not None:
        return out + [Finding("A", name, False, "alpha reads only memory that D makes valid", g.message,
                              {"x": trace.describe(vals, copies).get("x", {})}, [name])]
    if ra.status in ("timeout", "error"):
        return out + [_failed_run("A", name, "D excludes undefined behaviour of the C function", ra, [name])]
    if _no_body(ra):
        return out + [_no_body_finding("A", name, ob, _no_body(ra), [name])]
    p = _c_ub(ra)
    if p is not None:
        vals = trace.values_from_trace(p["trace"])
        where = f"{p['function']}, {p['file'].split('/')[-1]}:{p['line']}"
        return out + [Finding("A", name, False, "D excludes undefined behaviour of the C function",
                              f"C execution is undefined ({p['description']} in {where}); strengthen `requires`",
                              {"x": trace.describe(vals, ha.copies).get("x", {})}, [name])]
    g, vals = _goal(hc, rc, "beta")
    if g is not None:
        return out + [Finding("A", name, False, "beta reads only memory that D makes valid", g.message,
                              {"x": trace.describe(vals, copies).get("x", {})}, [name])]
    for g in hc.goals:
        if g.key.startswith("obl:") and rc.goals.get(g.line) == "satisfied":
            _, vals = _goal(hc, rc, g.key)
            return out + [Finding("A", name, False, f"obligation holds on every C transition: {g.message}",
                                  "the C function violates the contract's transition obligation",
                                  {"x": trace.describe(vals, copies).get("x", {})}, [name])]
    exh, detail = _exhaustive_note(cx, ra, [name])
    return out + [Finding("A", name, True, ob, detail, exhaustive=exh)]


def _edge_requirement(cx, e) -> Finding:
    if not checks._edge_ready(cx, e):
        return Finding("A", e.key(), False, "edge can be checked", "producer or consumer contract missing",
                       affected=[e.producer, e.consumer])
    rp = checks._target_param(cx, e)
    ret_t = cx.sigs[e.producer].ret
    want_t = dict(cx.sigs[e.consumer].params).get(rp)
    if want_t is None:
        return Finding("A", e.key(), True, "data-flow edge",
                       f"{e.consumer}.{e.param} is not a target input (consumed by the mapping)", exhaustive=True)
    same_type = compatible(strip_ref(ret_t), strip_ref(want_t))
    st = cx.state.edges.get(e.key())
    ob_direct = "producer output is directly the consumer input (identity adapter)"
    cex, exh, note = None, False, ""
    if same_type:
        try:
            hc = H.harness_edge(cx.project, cx, e, rp, "cover")
            ha = H.harness_edge(cx.project, cx, e, rp, "assert")
        except GAPS as ex:
            return _inconclusive("A", e.key(), ob_direct, f"CBMC harness: {_gap(ex)}", [e.producer, e.consumer])
        rc = _run(cx, hc, ub=False)
        if rc.status not in ("pass", "fail"):
            return _failed_run("A", e.key(), ob_direct, rc, [e.producer, e.consumer])
        ra = _run(cx, ha, ub=True, unwinding_assertions=True)
        if _no_body(ra):
            return _no_body_finding("A", e.key(), ob_direct, _no_body(ra), [e.producer, e.consumer])
        rc = _defined_rerun(cx, hc, rc, ra, "edge")
        g, vals = _goal(hc, rc, "edge")
        if g is not None and _ub_gate("A", e.key(), ob_direct, ra, [e.producer, e.consumer], rc) is not None:
            return _ub_gate("A", e.key(), ob_direct, ra, [e.producer, e.consumer], rc)
        if g is not None:
            cex = {"source value at the edge": f"{e.producer}(x)",
                   f"beta_{e.producer}(v)": trace.collect(vals, f"beta_{e.producer}(v)"),
                   f"alpha_{e.consumer}(v)": trace.collect(vals, f"alpha_{e.consumer}(v)"),
                   "x": trace.describe(vals, hc.copies).get("x", {})}
        else:
            exh, note = _exhaustive_note(cx, ra, [e.producer, e.consumer])
            if not _reached(hc, rc, "reach"):
                if st is not None:
                    st.requirement = "direct"
                return Finding("A", e.key(), True, ob_direct,
                               f"no defined execution of {e.producer} that {e.consumer} accepts within the bound "
                               f"({_bounds_note(cx)}): nothing was compared", vacuous_bound=True)
    direct = same_type and cex is None
    cx.__dict__.setdefault("_edge_exhaustive", {})[e.key()] = direct and exh
    if st is not None:
        st.requirement = "direct" if direct else "adapter"
    if direct:
        return Finding("A", e.key(), True, ob_direct, note, exhaustive=exh)
    why = (f"types differ: {e.producer} returns {ret_t}, {e.consumer} expects {want_t}" if not same_type
           else "same type but the values differ (an adapter is needed)")
    if cx.project.direct_composition:
        return Finding("A", e.key(), False, "direct composition is required", why, counterexample=cex,
                       affected=[e.producer, e.consumer])
    return Finding("A", e.key(), True, "adapter required (existence: check C)", why)


# ------------------------------------------------------------------ check B


def check_b(cx) -> list[Finding]:
    return [_proofs.upgrade_b(cx, name, _b_one(cx, name), lambda name=name: _b_one(cx, name))
            for name in cx.contracts]


def _b_one(cx, name: str) -> Finding:
    ob = "alpha(x1) = alpha(x2) => beta(x1, f(x1)) = beta(x2, f(x2))"
    try:
        hc = H.harness_b(cx.project, cx, name, "cover")
        ha = H.harness_b(cx.project, cx, name, "assert")
    except GAPS as e:
        return _inconclusive("B", name, ob, f"CBMC harness: {_gap(e)}", [name])
    rc = _run(cx, hc, ub=False)
    if rc.status not in ("pass", "fail"):
        return _failed_run("B", name, ob, rc, [name])
    ra = _run(cx, ha, ub=True, unwinding_assertions=True)
    if _no_body(ra):
        return _no_body_finding("B", name, ob, _no_body(ra), [name])
    rc = _defined_rerun(cx, hc, rc, ra, "B")
    g, vals = _goal(hc, rc, "B")
    if g is not None and _ub_gate("B", name, ob, ra, [name], rc) is not None:
        return _ub_gate("B", name, ob, ra, [name], rc)
    if g is not None:
        sig = cx.sigs[name]
        m = cx.contracts[name]
        xs = trace.describe(vals, hc.copies)
        posts = list(m.gamma_post)
        found = {"x1": xs.get("x1", {}), "x2": xs.get("x2", {}),
                 "alpha(x1) = alpha(x2)": _one([trace.collect(vals, f"alpha.{rp}") for rp, _ in sig.params]),
                 "beta(x1, f(x1))": _one([trace.collect(vals, f"beta1.{k}") for k in ["ret"] + posts]),
                 "beta(x2, f(x2))": _one([trace.collect(vals, f"beta2.{k}") for k in ["ret"] + posts])}
        if cx.prog.mutable_globals:
            return _inconclusive("B", name, ob, "CBMC found two runs with equal alpha and different beta, but the "
                                 f"program has mutable globals ({', '.join(sorted(cx.prog.mutable_globals))}) that the "
                                 "second run sees after the first: not a counterexample", [name])
        return Finding("B", name, False, ob, "the target function cannot exist: two source inputs collapse to the "
                       "same target input but require different target outputs", found, [name])
    if not _reached(hc, rc, "reach"):
        return Finding("B", name, True, ob, f"no two defined executions within the bound ({_bounds_note(cx)}): "
                       "nothing was compared", vacuous_bound=True)
    exh, note = _exhaustive_note(cx, ra, [name])
    return Finding("B", name, True, ob, note, exhaustive=exh)


def _one(xs):
    return xs[0] if len(xs) == 1 else xs


# ------------------------------------------------------------------ C, D, E (W2-checks)
#
# Harnesses in harness_cde.py; verdicts as for A / B: a covered goal is a counterexample only when
# the assertion run of the same harness finds no undefined behaviour of the C (and, for two runs in
# one harness, the program has no mutable globals the second run would see); a pass is exhaustive
# only with the unwinding assertions holding and no input cut by N; gaps / errors / timeouts are
# inconclusive.


def _decide(cx, check, subject, ob, build, deps):
    """Build and run one harness (cover + assert). (hc, rc, ra) or an inconclusive Finding."""
    try:
        hc = build("cover")
        ha = build("assert")
    except GAPS as e:
        return _inconclusive(check, subject, ob, f"CBMC harness: {_gap(e)}", deps)
    if isinstance(hc, tuple):
        hc, ha = hc[0], ha[0]
    rc = _run(cx, hc, ub=False)
    if rc.status not in ("pass", "fail"):
        return _failed_run(check, subject, ob, rc, deps)
    ra = _run(cx, ha, ub=True, unwinding_assertions=True)
    if _no_body(ra):
        return _no_body_finding(check, subject, ob, _no_body(ra), deps)
    return hc, rc, ra


def _refutation_gate(cx, check, subject, ob, ra, deps, two_runs: bool) -> Finding | None:
    gate = _ub_gate(check, subject, ob, ra, deps)
    if gate is not None:
        return gate
    if two_runs and cx.prog.mutable_globals:
        return _inconclusive(check, subject, ob, "CBMC found a violation, but the program has mutable globals ("
                             f"{', '.join(sorted(cx.prog.mutable_globals))}) that the second run sees after the "
                             "first: not a counterexample", deps)
    return None


def _edge_site(cx, e):
    from ..conversions import Site
    return Site(e.producer, e.consumer, e.caller, checks._target_param(cx, e), {e.param: ("ret",)}, None, e.line,
                e.key())


def _pairs_cex(vals, hc, s1, s2):
    xs = trace.describe(vals, hc.copies)
    g = s1.consumer
    return {f"v1 from {s1.producer}": xs.get("x1", {}), f"v2 from {s2.producer}": xs.get("x2", {}),
            "beta(v1) = beta(v2)": trace.collect(vals, "beta1"),
            f"alpha_{g}(v1)": trace.collect(vals, "alpha1"), f"alpha_{g}(v2)": trace.collect(vals, "alpha2")}


def _pairs(cx, check, subject, ob, s1, s2, deps):
    """('cex', counterexample) | ('pass', Finding-ready (exhaustive, note)) | ('vacuous', note) |
    ('undecided', Finding)."""
    from . import harness_cde as HC
    r = _decide(cx, check, subject, ob, lambda mode: HC.harness_pairs(cx.project, cx, s1, s2, mode), deps)
    if isinstance(r, Finding):
        return "undecided", r
    hc, rc, ra = r
    g, vals = _goal(hc, rc, "pair")
    if g is not None:
        gate = _refutation_gate(cx, check, subject, ob, ra, deps, True)
        if gate is not None:
            return "undecided", gate
        return "cex", _pairs_cex(vals, hc, s1, s2)
    if not _reached(hc, rc, "reach"):
        return "vacuous", f"no defined producer executions the consumer accepts within the bound ({_bounds_note(cx)})"
    return "pass", _exhaustive_note(cx, ra, sorted({s1.producer, s2.producer, s1.consumer}))


# ------------------------------------------------------------------ check C


def check_c(cx) -> list[Finding]:
    out = []
    for e in cx.project.edges:
        if not checks._edge_ready(cx, e) or checks._target_param(cx, e) is None:
            continue
        st = cx.state.edges.get(e.key())
        if st is not None and st.requirement == "direct":
            out.append(Finding("C", e.key(), True, "identity adapter suffices",
                               exhaustive=cx.__dict__.get("_edge_exhaustive", {}).get(e.key(), False)))
            continue
        ob = f"beta_{e.producer}(v1) = beta_{e.producer}(v2) => alpha_{e.consumer}(v1) = alpha_{e.consumer}(v2)"
        deps = [e.producer, e.consumer]
        s = _edge_site(cx, e)
        kind, r = _pairs(cx, "C", e.key(), ob, s, s, deps)
        if kind == "undecided":
            out.append(r)
            continue
        if kind == "cex":
            f = Finding("C", e.key(), False, ob, "no adapter can exist: the producer's target value merges values "
                        "the consumer's mapping distinguishes",
                        {"v1": r[f"v1 from {e.producer}"], "v2": r[f"v2 from {e.producer}"],
                         f"beta_{e.producer}(v1) = beta_{e.producer}(v2)": r["beta(v1) = beta(v2)"],
                         f"alpha_{e.consumer}(v1)": r[f"alpha_{e.consumer}(v1)"],
                         f"alpha_{e.consumer}(v2)": r[f"alpha_{e.consumer}(v2)"]}, deps)
        elif kind == "vacuous":
            f = Finding("C", e.key(), True, ob, f"{r}: nothing was compared", vacuous_bound=True)
        else:
            f = Finding("C", e.key(), True, ob, r[1], exhaustive=r[0])
        out.append(f)
        if st is not None:
            if not f.ok:
                st.requirement, st.status = "impossible", "falsified"
            elif not f.vacuous_bound:
                st.status = "validated"
    return out


# ------------------------------------------------------------------ check D


def check_d(cx) -> list[Finding]:
    from .. import adequacy
    out = []
    for ep in cx.project.entry_points:
        obs = cx.project.observations.get(ep, ["ret"])
        m = cx.contracts.get(ep)
        if m is None:
            continue
        out.append(_d_entry(cx, ep, obs, m))
        for callee, k in checks._call_sites(cx, ep):
            mf = cx.contracts.get(callee)
            if mf is not None:
                out.append(_d_cut(cx, ep, obs, callee, k, mf, m))
    for ep, client in cx.project.clients.items():
        try:
            m = client.adapter()
        except Exception as e:   # noqa: BLE001 (a malformed requires text)
            out.append(Finding("D", ep, False, "client requires parses", str(e)))
            continue
        for callee, k in checks._call_sites(cx, ep):
            mf = cx.contracts.get(callee)
            if mf is not None:
                out.append(_d_cut(cx, ep, client.observations, callee, k, mf, m))
    try:
        ds = adequacy.decoders(cx)
    except Exception as e:      # noqa: BLE001 (malformed decoder text)
        return out + [Finding("D", "decoder", False, "decoders parse", str(e))]
    for d in ds:
        deps = [x for x in (d.ep, d.callee) if x in cx.state.functions]
        out.append(_inconclusive("D", f"decoder:{d.point}", "the decoder reproduces the observations",
                                 "decoders are not checked on the CBMC back end yet: undecided", deps))
    return out


def _d_entry(cx, ep, obs, m) -> Finding:
    from .. import adequacy
    from . import harness_cde as HC
    ob = f"beta_{ep} keeps every observation of {ep} ({', '.join(obs)})"
    try:
        saved = adequacy.saved_terms(cx, ep)
    except (ValueError, KeyError) as e:
        return _inconclusive("D", ep, ob, f"saved state: {e}", [ep])
    r = _decide(cx, "D", ep, ob, lambda mode: HC.harness_d_entry(cx.project, cx, ep, obs, m, saved, mode), [ep])
    if isinstance(r, Finding):
        f = r
    else:
        hc, rc, ra = r
        g, vals = _goal(hc, rc, "D")
        if g is not None:
            gate = _refutation_gate(cx, "D", ep, ob, ra, [ep], True)
            if gate is not None:
                f = gate
            else:
                xs = trace.describe(vals, hc.copies)
                nb = 1 + len(m.gamma_post)
                f = Finding("D", ep, False, ob, f"beta_{ep} merges outcomes that the outside world can tell apart",
                            {"x1": xs.get("x1", {}), "x2": xs.get("x2", {}),
                             "beta (equal)": _one([trace.collect(vals, f"beta.{j}") for j in range(nb)]),
                             "observations x1": _obs_values(vals, obs, "obs1"),
                             "observations x2": _obs_values(vals, obs, "obs2")}, [ep])
        elif not _reached(hc, rc, "reach"):
            f = Finding("D", ep, True, ob, f"no two defined executions within the bound ({_bounds_note(cx)}): "
                        "nothing was compared", vacuous_bound=True)
        else:
            exh, note = _exhaustive_note(cx, ra, [ep])
            f = Finding("D", ep, True, ob, note, exhaustive=exh)
    if saved is not None or any(o != "ret" for o in obs):
        f.detail = (f.detail + " " if f.detail else "") + f"[{adequacy.saved_note(cx, ep)}]"
    return f


def _obs_values(vals, obs, rid):
    out = []
    for o in obs:
        v = trace.collect(vals, f"{rid}.{o}")
        if v != "?":
            out.append(v)
    return out


def _d_cut(cx, ep, obs, callee, k, mf, m_ep) -> Finding:
    from . import harness_cde as HC
    effects = checks._has_effects(cx.prog[callee])
    subject = f"{callee}@{ep}"
    ob = (f"beta_{callee} at call #{k + 1} in {ep} keeps its effects: equal target transitions => "
          f"equal observations of {ep}" if effects else
          f"beta_{callee} at call #{k + 1} in {ep}: equal target values => equal observations of {ep}")
    r = _decide(cx, "D", subject, ob, lambda mode: HC.harness_cut(cx.project, cx, ep, obs, callee, k, mf, m_ep,
                                                                    effects, mode), [callee])
    if isinstance(r, Finding):
        return r
    hc, rc, ra = r
    g, vals = _goal(hc, rc, "D")
    if g is not None:
        gate = _refutation_gate(cx, "D", subject, ob, ra, [callee], True)
        if gate is not None:
            return gate
        nb = 1 + len(mf.gamma_post)
        b1 = _one([trace.collect(vals, f"beta1.{j}") for j in range(nb)])
        xs = trace.describe(vals, hc.copies)
        cex = {f"{ep} inputs": xs.get("x", {}),
               f"another transition of {callee} (its inputs)": xs.get("y", {}),
               f"beta_{callee} (equal)": b1,
               "observations with v1": _obs_values(vals, obs, "obs1"),
               "observations with v2": _obs_values(vals, obs, "obs2")}
        why = (f"beta_{callee} drops an effect of {callee} (its result or a write through a pointer) that {ep} "
               "later makes observable" if effects else
               f"beta_{callee} erases information that {ep} later makes observable")
        return Finding("D", subject, False, ob, why, cex, [callee])
    exh, note = _exhaustive_note(cx, ra, [ep])
    if not _reached(hc, rc, "reach"):
        if exh:
            return Finding("D", subject, True, ob, f"call #{k + 1} of {callee} is unreachable under requires_{ep} "
                           f"({note})", exhaustive=True)
        return Finding("D", subject, True, ob, f"call #{k + 1} of {callee} is not reached by any execution of {ep} "
                       f"within the bound ({_bounds_note(cx)}): nothing was compared", vacuous_bound=True)
    return Finding("D", subject, True, ob, note, exhaustive=exh)


# ------------------------------------------------------------------ check E (conversions.py on CBMC)


def check_e(cx) -> list[Finding]:
    """Constraint 2 on every flow site (eq. 2 for the given / identity / constructed conversions,
    eq. 3 for sites check C does not cover), then fan-in; decision order of conversions._e_site."""
    from .. import conversions
    from ..state import EdgeState
    if cx.project.direct_composition:
        return []
    out = []
    try:
        all_sites = conversions.sites(cx)
    except GAPS as e:
        return [_inconclusive("E", "flow sites", "flow sites can be computed", _gap(e), [])]
    for s in all_sites:
        st = cx.state.edges.get(s.key)
        if st is None:
            st = cx.state.edges[s.key] = EdgeState(s.key, s.producer, s.consumer, s.rparam, s.caller)
        f = _e_site(cx, s, st)
        res = getattr(f, "conv_result", None)
        if res is not None:
            st.requirement, st.adapter, st.status = res
        out.append(f)
    return out + _fan_in(cx, all_sites)


def _e_site(cx, s, st) -> Finding:
    from .. import conversions as CV
    from ..syntax import SyntaxError_, parse_term, print_term
    from . import harness_cde as HC
    ob = f"c(beta_{s.producer}(v)) = alpha_{s.consumer}.{s.rparam}(v)"
    deps = [s.producer, s.consumer]
    have, want = CV.value_type(cx, s), CV.want_type(cx, s)

    def done(ok, detail, requirement, adapter, status, cex=None, affected=(), exhaustive=False, obligation=ob,
             undecided=None):
        f = Finding("E", s.key, ok, obligation, detail, cex, list(affected), exhaustive=exhaustive)
        if undecided is not None:
            f.unsupported, f.timed_out = (not undecided.timed_out), undecided.timed_out
        f.conv_result = (requirement, adapter, status)
        return f
    edge_c = len(s.binding) == 1 and next(iter(s.binding.values())) == ("ret",) and \
        s.key in {e.key() for e in cx.project.edges}
    if edge_c and st.requirement == "impossible":
        return done(True, "no conversion can exist (check C)", "impossible", None, "impossible")
    # the terms, in conversions._e_site's order: the given one, identity, the deterministic candidates
    terms, texts, given = [], [], None
    if st.adapter:
        try:
            term = parse_term(st.adapter, cx.structs)
            CV.typecheck(term, have, want, cx.structs)
        except (SyntaxError_, dsl.AdapterTypeError, ValueError, KeyError) as e:
            return done(False, f"given conversion `{st.adapter}` is ill-formed: {e}", "adapter", st.adapter,
                        "refuted", {"conversion": st.adapter})
        given = 0
        terms.append(term)
        texts.append(st.adapter)
    ident = None
    if given is None and CV.conv_compatible(have, want):
        ident = len(terms)
        terms.append(dsl.Var("v"))
        texts.append("v")
    try:
        for term in CV.candidates(have, want, cx.structs):
            text = print_term(term)
            if text in texts:
                continue
            try:
                CV.typecheck(term, have, want, cx.structs)
            except dsl.AdapterTypeError:
                continue
            terms.append(term)
            texts.append(text)
    except GAPS as e:
        return done(True, f"conversion check not applicable: {_gap(e)}", st.requirement, st.adapter, "unchecked",
                    undecided=_inconclusive("E", s.key, ob, "", deps))
    r = _decide(cx, "E", s.key, ob, lambda mode: HC.harness_conv(cx.project, cx, s, terms, have, mode), deps)
    if isinstance(r, Finding):
        return done(True, r.detail, st.requirement, st.adapter, "unchecked", undecided=r)
    hc, rc, ra = r
    gaps = HC.harness_conv(cx.project, cx, s, terms, have, "cover")[1]
    if not _reached(hc, rc, "reach"):
        return done(True, f"no defined producer execution the consumer accepts within the bound "
                    f"({_bounds_note(cx)}): nothing was compared", st.requirement, st.adapter, "unchecked",
                    undecided=_inconclusive("E", s.key, ob, "", deps))
    ub = _c_ub(ra) if ra.status in ("pass", "fail") else None
    undecided_assert = ra.status not in ("pass", "fail")
    exh, note = _exhaustive_note(cx, ra, [s.producer, s.consumer])

    def verdict(i):
        """'pass' | ('cex', counterexample) | 'undecided' for term i."""
        if i in gaps:
            return "undecided"
        g, vals = _goal(hc, rc, f"conv:{i}")
        if g is None:
            return "pass"
        if ub is not None or undecided_assert:
            return "undecided"
        xs = trace.describe(vals, hc.copies)
        return "cex", CV._plain({"producer input x": xs.get("x", {}), "beta_f(v)": trace.collect(vals, "beta_f(v)"),
                                 "c(beta_f(v))": trace.collect(vals, f"c{i}(beta_f(v))"),
                                 "alpha_g(v)": trace.collect(vals, "alpha_g(v)")})

    def verified(i, how):
        text = texts[i]
        if exh:
            return done(True, f"{how} conversion `{text}` verified ({note})", "adapter", text, "verified",
                        exhaustive=True)
        return done(True, f"{how} conversion `{text}` holds on every bounded producer execution ({note})",
                    "adapter", text, "validated")
    undecided = [texts[i] for i in range(len(terms)) if verdict(i) == "undecided"]
    refuted = None
    if given is not None:
        v = verdict(given)
        if v == "pass":
            return verified(given, "given")
        if v == "undecided":
            return done(True, f"given conversion `{st.adapter}` undecided: {gaps.get(given, 'CBMC')}",
                        "adapter", st.adapter, "unchecked", undecided=_inconclusive("E", s.key, ob, "", deps))
        refuted = (st.adapter, v[1])
    if ident is not None and verdict(ident) == "pass":
        f = verified(ident, "identity")
        f.conv_result = ("direct", None, f.conv_result[2])
        f.obligation = "producer value is directly the consumer input (identity conversion)"
        return f
    if not edge_c:
        ob3 = f"beta_{s.producer}(v1) = beta_{s.producer}(v2) => alpha_{s.consumer}(v1) = alpha_{s.consumer}(v2)"
        kind, r3 = _pairs(cx, "E", s.key, ob3, s, s, deps)
        if kind == "cex":
            return done(False, "no conversion can exist: the producer's target value merges values the consumer's "
                        "mapping distinguishes", "impossible", None, "impossible", r3, deps, obligation=ob3)
    start = 0 if given is None else 1
    for i in range(start, len(terms)):
        if i == ident:
            continue
        if verdict(i) == "pass":
            f = verified(i, "constructed")
            if refuted is not None:
                f.ok, f.counterexample = False, {"conversion": refuted[0], **refuted[1]}
                f.detail = f"given conversion `{refuted[0]}` is refuted (eq. 2); replaced: {f.detail}"
            return f
    if refuted is not None:
        return done(False, f"conversion `{refuted[0]}` is refuted (eq. 2) and no deterministic candidate passes",
                    "adapter", refuted[0], "refuted", {"conversion": refuted[0], **refuted[1]})
    detail = (f"a conversion exists (eq. 3) but none of {len(terms)} deterministic candidates is correct; "
              "ask the LLM (resolve)")
    if undecided:
        return done(True, detail + f" ({len(undecided)} undecided on CBMC: {', '.join(undecided[:4])})",
                    "adapter", None, "missing", undecided=_inconclusive("E", s.key, ob, "", deps))
    return done(True, detail, "adapter", None, "missing")


def _fan_in(cx, all_sites) -> list[Finding]:
    from ..conversions import value_type
    groups = {}
    for s in all_sites:
        st = cx.state.edges.get(s.key)
        if st is None or st.requirement == "impossible":
            continue
        groups.setdefault((s.consumer, s.rparam), []).append(s)
    out = []
    for (g, rp), ss in groups.items():
        for i in range(len(ss)):
            for j in range(i + 1, len(ss)):
                a, b = ss[i], ss[j]
                if a.producer == b.producer or not compatible(value_type(cx, a), value_type(cx, b)):
                    continue
                subj = f"fan-in {g}.{rp} <- {a.producer}@{a.caller}, {b.producer}@{b.caller}"
                ob = f"beta_{a.producer}(v1) = beta_{b.producer}(v2) => alpha_{g}(v1) = alpha_{g}(v2)"
                kind, r = _pairs(cx, "E", subj, ob, a, b, [])
                if kind == "undecided":
                    r.affected = []
                    out.append(r)
                elif kind == "cex":
                    out.append(Finding("E", subj, False, ob,
                                       "no conversion shared by both flows can exist: equal Rust values that the "
                                       "consumer must tell apart; conversions must sit at the producers "
                                       f"(per flow: {a.key}, {b.key})", r, []))
                elif kind == "vacuous":
                    out.append(Finding("E", subj, True, ob, f"{r}: nothing was compared", vacuous_bound=True))
                else:
                    out.append(Finding("E", subj, True, ob, "one conversion at the consumer could serve both flows; "
                                       + r[1], exhaustive=r[0]))
    return out


# ------------------------------------------------------------------ driver


def run_checks_cbmc(project, state, which: str = "ABCDE") -> list[Finding]:
    from ..state import EdgeState
    for e in project.edges:
        state.edges.setdefault(e.key(), EdgeState(e.key(), e.producer, e.consumer, e.param, e.caller))
    cx = checks.Context(project, state)
    findings = []
    for c in which:
        if c != "A" and any(not f.ok and f.check == "A" and f.subject in cx.contracts for f in findings):
            for f in findings:
                if f.check == "A" and not f.ok:
                    for a in f.affected:
                        cx.contracts.pop(a, None)
        if c == "A":
            findings += check_a(cx)
        elif c == "B":
            findings += check_b(cx)
        elif c == "C":
            findings += check_c(cx)
        elif c == "D":
            findings += check_d(cx)
        elif c == "E":
            findings += check_e(cx)
    checks._record(state, findings)
    return findings

"""Constraint 2 of the note (Step 4): conversions on data-flow edges.

A *flow site* is a Rust-level data flow inside one caller: the Rust caller obtains a value
`v` from producer f and passes it, possibly converted, as Rust parameter `p` of consumer g:

    let v = f(alpha_f(x));   ...   g(.., c(v), ..)

A conversion `c` is a DSL term over the single variable `v` (the producer's target value),
e.g. `v`, `Strip(v)`, `Reverse(v)`, `Push(v, 0)`, `(v as u32)`, `v.1`,
`Person { age: v.name, name: v.age }`. Its type is the producer's Rust value type ->
the consumer's Rust parameter type (a `Vec<T>` also serves a `&[T]` parameter). It is
stored as text on `EdgeState.adapter`.

Which C values are linked. In the C caller, each consumer argument read by alpha_g.p is
bound to the producer's call:
    ("ret",)        the producer's return value (the call itself, or a local assigned from it)
    ("arg", q)      the same caller variable was passed as producer parameter q: a scalar is
                    the same value; a pointer is the same region, read in the producer's
                    POST-state (an out-buffer the producer filled)
    ("const", k), ("op", o, b1, b2)   small expressions over the above (e.g. `k + 1`)
A site exists only when every C parameter alpha_g.p reads is bound and at least one binding
carries the producer's output. The flowing Rust value is beta_f.ret, or beta_f.post.r when
the bound buffer is the C memory behind a `&mut` Rust parameter r of the producer.

Checks (finding kind "E"), with y(v) the consumer's C inputs built from the binding and
v = (x, f(x)) ranging over every producer execution admitted by D_f (a superset of the
values the caller can actually produce):

  eq. (2)  c is correct on the flow:     D_f(x) ∧ D_g(y(v))  ⇒  c(beta_f(v)) = alpha_g(y(v))
  eq. (3)  some c exists:                beta_f(v1) = beta_f(v2) ∧ D_g(y1) ∧ D_g(y2) ⇒ alpha_g(y1) = alpha_g(y2)
  fan-in   one c shared by producers f_i, f_j feeding g.p (same Rust type):
                                          beta_fi(v1) = beta_fj(v2) ∧ D_g(y1) ∧ D_g(y2) ⇒ alpha_g(y1) = alpha_g(y2)

eq. (2) is decided bounded over the producer's paths (as `checks._edge_query`), and then
unboundedly: exhaustive enumeration (loop-free code without arrays), or over an arbitrary
outcome of f constrained by its proved summary (`checks._summary`: the obligations hold on
every terminating run, for every input size), as `checks._by_summaries` does for B/D.

Construction (the note: "construct c and verify"): when eq. (3) holds and no c is given,
deterministic, type-directed candidates are tried in order (identity, Strip, Reverse,
Push(v, 0), Init, Reverse∘Strip, casts, field projections, struct / tuple re-packing) and
the first one passing eq. (2) is kept. Otherwise `resolve` asks the LLM (one request per
site, offline-capable) and checks each answer with eq. (2); a refuted answer goes back with
its counterexample (CEGIS, at most MAX_LLM_ROUNDS rounds per site).

Failures of eq. (2) and fan-in concern the conversion, not the contracts: such findings
have no `affected` functions and never change a mapping status. A failure of eq. (3) on a
site that check C does not cover (out-buffer flows) is a contract inadequacy, exactly like a
check C failure, and affects producer and consumer.

Insertion: `rust_helpers` renders each verified conversion as a Rust function
`fn conv_<site>(v: &T) -> U` (`rust_expr`); `implement.assemble` puts the helpers in the
crate and `implement.impl_request` tells the caller's implementer to apply them on that
call. Fan-in failures mean a helper per flow (at the producer's side of the call), never one
wrapper around the consumer.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import z3
from pycparser import c_ast

from . import deadline, dsl
from .cfront import CInputs, CUnsupported, RegionInfo, arith_conv, make_c_inputs, promote
from .engine import Outcome
from .flows import Flow, all_flows
from .semantics import EvalError, TermEval
from .syntax import SyntaxError_, parse_term, print_term
from .types import (CInt, CPtr, CStruct, CVoid, RInt, ROption, RRef, RSlice, RStruct, RTuple, RUnit, RVec,
                    TAny, compatible, rust_of, strip_ref)
from .values import IntV, PtrV, StructV, val_eq

MAX_LLM_ROUNDS = 3          # CEGIS rounds per site
MAX_REPACKINGS = 64         # struct / tuple re-packing candidates per site


# ------------------------------------------------------------- syntactic flows


@dataclass
class Site:
    """A Rust-level flow: producer value -> consumer Rust parameter `rparam`."""
    producer: str
    consumer: str
    caller: str
    rparam: str
    binding: dict              # restricted to the C params alpha_g.rparam reads
    out: str | None            # None: beta_f.ret flows; else the producer's &mut Rust param
    line: int
    key: str = ""

    def describe(self) -> str:
        val = "return value" if self.out is None else f"`{self.out}` (after the call)"
        return (f"in {self.caller} (line {self.line}): {self.producer}'s Rust {val} is passed as "
                f"`{self.rparam}` of {self.consumer}")


def flows(project) -> list[Flow]:
    """Every (producer call, later consumer call) pair inside one caller whose binding carries the
    producer's output (`flows.py`: return values, fields of them, objects written through pointers)."""
    cache = project.__dict__.setdefault("_flows_cache", None)
    if cache is not None:
        return cache
    prog = project.program
    out = [fl for fl in all_flows(prog, set(prog.functions))
           if any(_carries_output(b, dict(prog[fl.producer].params)) for b in fl.binding.values())]
    project.__dict__["_flows_cache"] = out
    return out


def _carries_output(b, ptypes) -> bool:
    if b[0] in ("ret", "ret_field", "ret_ref"):
        return True
    if b[0] == "deref":
        t = ptypes.get(b[1])
        return isinstance(t, CPtr) and not t.const
    if b[0] == "arg":
        t = ptypes.get(b[1])
        return isinstance(t, CPtr) and not t.const and not isinstance(t.elem, CVoid)
    if b[0] == "op":
        return _carries_output(b[2], ptypes) or _carries_output(b[3], ptypes)
    return False


def sites(cx) -> list[Site]:
    """Rust-level flow sites under the current contracts (see module docstring)."""
    out, seen = [], {}
    edge_keys = {e.key() for e in cx.project.edges}
    for fl in flows(cx.project):
        mf, mg = cx.contracts.get(fl.producer), cx.contracts.get(fl.consumer)
        if mf is None or mg is None or fl.producer not in cx.sigs or fl.consumer not in cx.sigs:
            continue
        cnames = {n for n, _ in cx.prog[fl.consumer].params}
        ptypes = dict(cx.prog[fl.producer].params)
        for rp, _ in cx.sigs[fl.consumer].params:
            reads = dsl.free_vars(mg.alpha.get(rp)) & cnames
            if not reads or not reads <= set(fl.binding):
                continue
            bnd = {q: fl.binding[q] for q in sorted(reads)}
            if not any(_carries_output(b, ptypes) for b in bnd.values()):
                continue
            outp = None
            bufs = {b[1] for b in bnd.values() if b[0] in ("arg", "deref") and isinstance(ptypes.get(b[1]), CPtr)}
            for r, t in mf.gamma_post.items():
                if bufs & dsl.free_vars(mf.alpha.get(r)):
                    outp = r
            if outp is None and isinstance(strip_ref(cx.sigs[fl.producer].ret), RUnit):
                continue          # nothing flows in Rust
            if outp is None and bufs and not bufs & dsl.free_vars(mf.gamma_ret):
                continue          # the object flows, but the producer's Rust exposes no new value of it
                                  # (e.g. a non-const pointer it only reads): no conversion to check
            s = Site(fl.producer, fl.consumer, fl.caller, rp, bnd, outp, fl.line)
            q0 = next(iter(bnd))
            k = f"{fl.producer}->{fl.consumer}.{q0}@{fl.caller}"
            if not (len(bnd) == 1 and bnd[q0] == ("ret",) and k in edge_keys):
                k = f"{fl.producer}->{fl.consumer}.{rp}@{fl.caller}"
            sig = (repr(bnd), outp)
            if k in seen:
                if seen[k] == sig:
                    continue
                k = f"{k}#{fl.line}"
            seen[k] = sig
            s.key = k
            out.append(s)
    return out


# ------------------------------------------------------------- types


def value_type(cx, s: Site):
    """Rust type of the value flowing out of the producer (owned)."""
    if s.out is None:
        return strip_ref(cx.sigs[s.producer].ret)
    return _owned(dict(cx.sigs[s.producer].params)[s.out])


def want_type(cx, s: Site):
    return dict(cx.sigs[s.consumer].params)[s.rparam]


def _owned(t):
    t = strip_ref(t)
    if isinstance(t, RRef):
        t = t.inner
    if isinstance(t, RSlice):
        return RVec(t.elem)
    return t


def _seq(t):
    t = strip_ref(t)
    if isinstance(t, RRef):
        t = t.inner
    return t.elem if isinstance(t, (RSlice, RVec)) else None


def conv_compatible(have, want) -> bool:
    """A conversion of type `have` can feed a Rust parameter of type `want` (`Vec<T>` is passed
    as `&[T]` / `&Vec<T>` by borrowing; `T` as `&T`)."""
    eh, ew = _seq(have), _seq(want)
    if eh is not None or ew is not None:
        return eh is not None and ew is not None and compatible(eh, ew)
    return compatible(rust_of(have), want)


def typecheck(term, have_t, want_t, structs):
    """Type of conversion `term` over `v: have_t`; raises dsl.AdapterTypeError if it is not a
    well-typed term of a type passable as `want_t`. Memory reads, Return, Pre/Post are illegal."""
    bad = [t for t in dsl.subterms(term) if isinstance(t, (dsl.Return, dsl.Pre, dsl.Post, dsl.Frame) +
                                                       dsl.MEMORY_READERS)]
    if bad or dsl.free_vars(term) - {"v"}:
        raise dsl.AdapterTypeError(f"a conversion is a term over `v` only: {dsl.pretty(term)}")
    tc = dsl.TypeChecker(dsl.CSig("conversion", [("v", have_t)], RUnit()), structs)
    t = tc.check(term, "alpha")
    if not conv_compatible(t, want_t):
        raise dsl.AdapterTypeError(f"conversion {dsl.pretty(term)} has type {t}, {want_t} expected")
    return t


# ------------------------------------------------------------- semantics


def apply(term, value, N):
    """c(value): the conversion evaluated on a Rust value (bounded N, or N=None)."""
    ev = TermEval(CInputs(None, {"v": value}, {}, {}, []), N)
    return ev.ev(term, None)


def _bind_value(b, pin, out):
    if b[0] == "ret":
        return out.value
    if b[0] == "ret_field":
        from .values import get_path
        return get_path(out.value, b[1])
    if b[0] == "deref":            # the object the producer wrote through pointer param b[1], by value
        from .values import get_path
        pa = pin.args[b[1]]
        ev = TermEval(pin, None, post_mem=out.post if isinstance(out.post, dict) else pin.mem, ret=out.value)
        if isinstance(pa.elem, CStruct):
            v = ev._read_struct(ev.mem["post"], pa, pa.elem, ())
        else:
            v = IntV(z3.Select(ev.mem["post"][pa.region], pa.off), pa.elem.bits, pa.elem.signed)
        return get_path(v, b[2])
    if b[0] == "arg":
        return pin.args[b[1]]
    if b[0] == "const":
        return IntV(z3.BitVecVal(b[1], 32), 32, True)
    x, y = _bind_value(b[2], pin, out), _bind_value(b[3], pin, out)
    t = arith_conv(promote(CInt(x.bits, x.signed)), promote(CInt(y.bits, y.signed)))
    from .values import convert_int
    x, y = convert_int(x, t.bits, t.signed).term, convert_int(y, t.bits, t.signed).term
    return IntV({"+": x + y, "-": x - y, "*": x * y}[b[1]], t.bits, t.signed)


def _coerce(v, t):
    from .values import convert_int
    if isinstance(t, CInt) and isinstance(v, IntV):
        return convert_int(v, t.bits, t.signed)
    return v


def consumer_inputs(cx, s: Site, pin: CInputs, out: Outcome, N, tag: str) -> CInputs:
    """The consumer's C inputs y(v): bound parameters from the producer's run, the others
    fresh (named by `tag`, so two copies with the same tag share them)."""
    fn = cx.prog[s.consumer]
    base = make_c_inputs(fn, N or 1, tag)
    args, mem, regions = dict(base.args), dict(base.mem), dict(base.regions)
    bound = set()
    for q, b in s.binding.items():
        qt = fn.sig.ptype(q)
        if b[0] == "ret_ref" and isinstance(qt, CPtr):
            # a pointer to a local holding the producer's result: a one-element region with it
            v = out.value
            for key in [k for k, r in regions.items() if r.param == q]:
                path = tuple(key[len(q) + 1:].split(".")) if key != q else ()
                leaf = v
                for f in path:
                    if not isinstance(leaf, StructV) or f not in leaf.fields:
                        raise CUnsupported(f"flow of {s.producer}'s result into {q}")
                    leaf = leaf.fields[f]
                if not isinstance(leaf, IntV):
                    raise CUnsupported(f"flow of {s.producer}'s result into {q}: field {key}")
                mem[key] = z3.Store(mem[key], z3.BitVecVal(0, 64), _coerce(leaf, regions[key].elem).term)
                regions[key] = RegionInfo(z3.BitVecVal(1, 64), regions[key].elem, q)
            args[q] = PtrV(q, z3.BitVecVal(0, 64), z3.BoolVal(False), qt.elem, qt.const)
            bound.add(q)
        elif b[0] == "arg" and isinstance(qt, CPtr):
            p, pa = b[1], pin.args[b[1]]
            if not isinstance(pa, PtrV) or isinstance(qt.elem, CVoid):
                raise CUnsupported(f"flow of {b[1]} into {q}")
            for key in [k for k, r in regions.items() if r.param == q]:
                pkey = p + key[len(q):]
                pr = pin.regions.get(pkey)
                if pr is None or (pr.elem.bits, pr.elem.signed) != (regions[key].elem.bits, regions[key].elem.signed):
                    raise CUnsupported(f"buffer {p} of {s.producer} does not match {q} of {s.consumer}")
                post = out.post if isinstance(out.post, dict) else {}
                mem[key] = post.get(pkey, pin.mem[pkey])
                regions[key] = RegionInfo(pr.size, regions[key].elem, q)
            args[q] = PtrV(q, pa.off, pa.null, qt.elem, qt.const)
            bound.add(q)
        else:
            args[q] = _coerce(_bind_value(b, pin, out), qt)
    bounds = [] if N is None else [z3.ULE(r.size, N) for r in regions.values() if r.param not in bound]
    return CInputs(fn, args, mem, regions, bounds, tag)


def _domain(m, inputs, N):
    ev = TermEval(inputs, N)
    return z3.And(list(inputs.bounds) + [ev.pred(d, "pre") for d in m.domain] or [z3.BoolVal(True)])


def _flowing(cx, s, pin, out, N):
    m = cx.contracts[s.producer]
    ev = TermEval(pin, N, post_mem=out.post, ret=out.value)
    return ev.ev(m.gamma_ret if s.out is None else m.gamma_post[s.out], None)


class _Model:
    """One site's bounded model: every in-bound producer path with the flowing value, the
    consumer inputs built from it, and alpha_g.p on them."""

    def __init__(self, cx, s: Site, ptag="f1.", gtag="g."):
        from .checks import Side
        self.cx, self.s = cx, s
        mf, mg = cx.contracts[s.producer], cx.contracts[s.consumer]
        self.side = Side(cx, s.producer, ptag)
        self.D = self.side.domain(mf)
        paths = self.side.paths(self.D)
        self.bound = any(p.outcome.kind == "bound" for p in paths)
        self.rows = []
        for p in paths:
            if p.outcome.kind != "ret":
                continue
            gin = consumer_inputs(cx, s, self.side.inputs, p.outcome, cx.N, gtag)
            beta = _flowing(cx, s, self.side.inputs, p.outcome, cx.N)
            alpha = TermEval(gin, cx.N).ev(mg.alpha[s.rparam], "pre")
            self.rows.append((p, beta, _domain(mg, gin, cx.N), alpha))

    def refute(self, term):
        """A producer execution on which c(beta_f(v)) != alpha_g(y(v)), or None (eq. 2, bounded)."""
        from .checks import _show, _solve
        N = self.cx.N
        for p, beta, Dg, alpha in self.rows:
            cv = apply(term, beta, N)
            m = _solve(self.D, p.cond, Dg, z3.Not(val_eq(cv, alpha, N)))
            if m is not None:
                return _plain({"producer input x": self.side.describe(m), "beta_f(v)": _show([beta], m),
                               "c(beta_f(v))": _show([cv], m), "alpha_g(v)": _show([alpha], m)})
        return None


def _plain(x):
    """Witness values as plain data: a `Vec` without a stated capacity is just its elements."""
    if isinstance(x, dict) and "vec" in x and x.get("cap") is None:
        return x["vec"]
    if isinstance(x, (list, tuple)):
        return type(x)(_plain(i) for i in x)
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    return x


def _pairs_query(cx, m1: _Model, m2: _Model):
    """beta(v1) = beta(v2) ∧ D ∧ D_g ∧ alpha_g(y1) != alpha_g(y2): a model, or None."""
    from .checks import _show, _solve
    N = cx.N
    for p1, b1, g1, a1 in m1.rows:
        for p2, b2, g2, a2 in m2.rows:
            m = _solve(m1.D, m2.D, p1.cond, p2.cond, g1, g2, val_eq(b1, b2, N), z3.Not(val_eq(a1, a2, N)))
            if m is not None:
                return _plain({f"v1 from {m1.s.producer}": m1.side.describe(m),
                               f"v2 from {m2.s.producer}": m2.side.describe(m), "beta(v1) = beta(v2)": _show([b1], m),
                               f"alpha_{m1.s.consumer}(v1)": _show([a1], m),
                               f"alpha_{m2.s.consumer}(v2)": _show([a2], m)})
    return None


def prove_unbounded(cx, s: Site, term) -> tuple[bool, str]:
    """eq. (2) for every input size over an arbitrary outcome of f constrained by its proved
    summary: D_f(x) ∧ Obl_f(x, o) ∧ D_g(y(x, o)) ⇒ c(beta_f(x, o)) = alpha_g(y(x, o)).
    Sound: the obligations hold on every terminating run (`summaries.prove`); without
    obligations, o is any outcome at all (a superset of the real ones)."""
    from . import product, spec
    from .checks import SOLVER_TIMEOUT_MS, _fresh_outcome, _summary
    mf, mg = cx.contracts[s.producer], cx.contracts[s.consumer]
    fn = cx.prog[s.producer]
    used = []
    try:
        pin = product.unbounded_inputs(fn, "cu.")
        out = _fresh_outcome(fn, pin, "cu.")
        fs = [_domain(mf, pin, None)]
        if mf.obligations:
            r = _summary(cx, s.producer)
            if r.obligations:
                ev = TermEval(pin, None, post_mem=out.post, ret=out.value)
                fs += [ev.pred(o, None) for o in mf.obligations]
                used = [dsl.pretty(o) for o in mf.obligations]
        gin = consumer_inputs(cx, s, pin, out, None, "gu.")
        fs.append(_domain(mg, gin, None))
        beta = _flowing(cx, s, pin, out, None)
        alpha = TermEval(gin, None).ev(mg.alpha[s.rparam], "pre")
        fs.append(z3.Not(val_eq(apply(term, beta, None), alpha, None)))
        sv = z3.Solver()
        sv.set("timeout", deadline.ms_left(SOLVER_TIMEOUT_MS))
        sv.add(*fs, *spec.instances(fs))
        res = sv.check()
    except (deadline.Timeout, CUnsupported, z3.Z3Exception, KeyError, TypeError, ValueError, EvalError) as e:
        return False, f"unbounded proof not finished: {type(e).__name__}"
    if res == z3.unsat:
        return True, "proved for all input sizes" + (f" from the summary {'; '.join(used)}" if used else "")
    return False, "unbounded proof failed (" + ("the summary does not determine the value" if res == z3.sat
                                                 else "undecided") + ")"


# ------------------------------------------------------------- candidates


def _projections(e, t, depth=0):
    """(term, type) for `e` and its struct fields / tuple items (not through sequences)."""
    yield e, t
    if depth > 2:
        return
    t = strip_ref(t)
    if isinstance(t, RStruct):
        for n, ft in t.fields:
            yield from _projections(dsl.Field(e, n), ft, depth + 1)
    elif isinstance(t, RTuple):
        for i, it in enumerate(t.items):
            yield from _projections(dsl.Field(e, i), it, depth + 1)


def _fillers(projs, want, name=None):
    """Terms of type `want` built from projections: same-named first, then other exact
    matches, then integer casts."""
    exact = [e for e, t in projs if compatible(rust_of(t), want) and not isinstance(strip_ref(t), (RStruct, RTuple))
             or (isinstance(strip_ref(t), (RStruct, RTuple)) and strip_ref(t) == strip_ref(want))]
    exact.sort(key=lambda e: 0 if isinstance(e, dsl.Field) and e.index == name else 1)
    out = list(exact)
    if isinstance(strip_ref(want), RInt):
        out += [dsl.Cast(e, strip_ref(want)) for e, t in projs
                if isinstance(strip_ref(t), RInt) and not compatible(t, want)]
    return out


def candidates(have, want, structs):
    """Deterministic conversion candidates for `v: have` -> `want`, most plausible first."""
    v = dsl.Var("v")
    if _seq(have) is not None and _seq(want) is not None:
        z = dsl.Const(0, TAny())
        yield from (v, dsl.Strip(v), dsl.Reverse(v), dsl.Push(v, z), dsl.Init(v), dsl.Reverse(dsl.Strip(v)),
                    dsl.Strip(dsl.Reverse(v)))
        return
    projs = list(_projections(v, have))
    w = strip_ref(want)
    if isinstance(w, (RStruct, RTuple)):
        names = [n for n, _ in w.fields] if isinstance(w, RStruct) else list(range(len(w.items)))
        types = [t for _, t in w.fields] if isinstance(w, RStruct) else list(w.items)
        opts = [_fillers(projs, t, n) for n, t in zip(names, types)]
        if compatible(have, want):
            yield v
        if not all(opts):
            return
        import itertools
        for combo in itertools.islice(itertools.product(*opts), MAX_REPACKINGS):
            if isinstance(w, RStruct):
                yield dsl.StructLit(w.name, tuple(zip(names, combo)))
            else:
                yield dsl.Tuple(tuple(combo))
        return
    for e in _fillers(projs, w):
        yield e
    if isinstance(w, ROption):
        for e in _fillers(projs, w.inner):
            yield dsl.SomeT(e)


# ------------------------------------------------------------- check E


def check_e(cx) -> list:
    """Constraint 2 on every flow site, then fan-in per consumer parameter."""
    from .checks import Finding, _memo
    from .state import EdgeState
    if cx.project.direct_composition:
        return []           # no conversion is allowed; check A already reports the edges
    out, models = [], {}
    all_sites = sites(cx)
    for s in all_sites:
        st = cx.state.edges.get(s.key)
        if st is None:
            st = cx.state.edges[s.key] = EdgeState(s.key, s.producer, s.consumer, s.rparam, s.caller)
        extra = [st.adapter, st.requirement, repr(s.binding), s.out, s.rparam]
        f = _memo(cx, "E", s.key, [s.producer, s.consumer], lambda s=s, st=st: _e_site(cx, s, st, models), extra=extra)
        res = getattr(f, "conv_result", None)
        if res is not None:
            st.requirement, st.adapter, st.status = res
        out.append(f)
    out += _fan_in(cx, all_sites, models)
    return out


def _model(cx, s, models):
    if s.key not in models:
        models[s.key] = _Model(cx, s)
    return models[s.key]


def _e_site(cx, s: Site, st, models):
    from .checks import Finding
    ob = f"c(beta_{s.producer}(v)) = alpha_{s.consumer}.{s.rparam}(v)"
    have, want = value_type(cx, s), want_type(cx, s)

    def done(ok, detail, requirement, adapter, status, cex=None, affected=(), exhaustive=False, proved=False,
             obligation=ob):
        f = Finding("E", s.key, ok, obligation, detail, cex, list(affected), exhaustive=exhaustive, proved=proved)
        f.conv_result = (requirement, adapter, status)
        return f
    edge_c = len(s.binding) == 1 and next(iter(s.binding.values())) == ("ret",) and \
        s.key in {e.key() for e in cx.project.edges}
    if edge_c and st.requirement == "impossible":
        return done(True, "no conversion can exist (check C)", "impossible", None, "impossible")
    try:
        model = _model(cx, s, models)
        tried, refuted = [], None
        if st.adapter:
            try:
                term = parse_term(st.adapter, cx.structs)
                typecheck(term, have, want, cx.structs)
            except (SyntaxError_, dsl.AdapterTypeError, ValueError, KeyError) as e:
                return done(False, f"given conversion `{st.adapter}` is ill-formed: {e}", "adapter", st.adapter,
                            "refuted", {"conversion": st.adapter})
            cex = model.refute(term)
            if cex is None:
                return _verified(cx, s, model, term, done, "given conversion")
            tried.append((st.adapter, cex))
            refuted = (st.adapter, cex)
        # identity first: does the producer's value already have the consumer's representation?
        ident = dsl.Var("v")
        if not tried and conv_compatible(have, want):
            cex = model.refute(ident)
            if cex is None:
                f = _verified(cx, s, model, ident, done, "identity")
                f.conv_result = ("direct", None, f.conv_result[2])
                f.obligation = "producer value is directly the consumer input (identity conversion)"
                return f
            tried.append(("v", cex))
        # existence (eq. 3): check C decides it for plain return-value edges
        if not edge_c:
            m2 = _Model(cx, s, ptag="f2.")
            cex3 = _pairs_query(cx, model, m2)
            if cex3 is not None:
                return done(False, "no conversion can exist: the producer's target value merges values the "
                            "consumer's mapping distinguishes", "impossible", None, "impossible", cex3,
                            [s.producer, s.consumer],
                            obligation=f"beta_{s.producer}(v1) = beta_{s.producer}(v2) => "
                                       f"alpha_{s.consumer}(v1) = alpha_{s.consumer}(v2)")
        for term in candidates(have, want, cx.structs):
            text = print_term(term)
            if any(text == t for t, _ in tried):
                continue
            try:
                typecheck(term, have, want, cx.structs)
            except dsl.AdapterTypeError:
                continue
            cex = model.refute(term)
            if cex is None:
                f = _verified(cx, s, model, term, done, "constructed")
                if refuted is not None:     # report the refutation; the edge keeps the verified replacement
                    f.ok, f.counterexample = False, {"conversion": refuted[0], **refuted[1]}
                    f.detail = f"given conversion `{refuted[0]}` is refuted (eq. 2); replaced: {f.detail}"
                return f
            tried.append((text, cex))
        if refuted is not None:
            return done(False, f"conversion `{refuted[0]}` is refuted (eq. 2) and no deterministic candidate "
                        "passes", "adapter", refuted[0], "refuted", {"conversion": refuted[0], **refuted[1]})
        return done(True, f"a conversion exists (eq. 3) but none of {len(tried)} deterministic candidates is "
                    "correct; ask the LLM (resolve)", "adapter", None, "missing")
    except (TypeError, KeyError, ValueError, AttributeError, EvalError, z3.Z3Exception) as e:
        return done(True, f"conversion check not applicable: {type(e).__name__}: {e}", st.requirement,
                    st.adapter, "unchecked")


def _verified(cx, s, model, term, done, how):
    """eq. (2) passed bounded: upgrade to a proof (exhaustive enumeration or summary route)."""
    text = print_term(term)
    exhaustive = not model.bound and cx.exhaustive(s.producer, s.consumer)
    if exhaustive:
        return done(True, f"{how} conversion `{text}` verified (exhaustive enumeration)", "adapter", text,
                    "verified", exhaustive=True)
    ok, why = prove_unbounded(cx, s, term)
    if ok:
        return done(True, f"{how} conversion `{text}` verified: {why}", "adapter", text, "verified",
                    exhaustive=True, proved=True)
    return done(True, f"{how} conversion `{text}` holds on every bounded producer path (N={cx.N}); {why}",
                "adapter", text, "validated")


def _fan_in(cx, all_sites, models) -> list:
    """For producers f_i != f_j of the same Rust type feeding g.p:
         beta_fi(v1) = beta_fj(v2) ∧ D_g(y1) ∧ D_g(y2)  ⇒  alpha_g(y1) = alpha_g(y2).
    A failure means no single conversion shared at g.p can serve both flows: the conversions
    must sit at the producers (one per flow, as `rust_helpers` inserts them)."""
    from .checks import Finding, _timed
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

                def run(a=a, b=b, subj=subj, ob=ob):
                    try:
                        m1 = _model(cx, a, models)
                        m2 = _Model(cx, b, ptag="f2.")
                        cex = _pairs_query(cx, m1, m2)
                    except (TypeError, KeyError, ValueError, AttributeError, EvalError, z3.Z3Exception) as e:
                        return Finding("E", subj, True, ob, f"not applicable: {type(e).__name__}")
                    if cex is not None:
                        return Finding("E", subj, False, ob,
                                       "no conversion shared by both flows can exist: equal Rust values that the "
                                       f"consumer must tell apart; conversions must sit at the producers "
                                       f"(per flow: {a.key}, {b.key})", cex, [])
                    ex = not m1.bound and not m2.bound and cx.exhaustive(a.producer, b.producer, g)
                    return Finding("E", subj, True, ob, "one conversion at the consumer could serve both flows",
                                   exhaustive=ex)
                out.append(_timed("E", subj, [], run))
    return out


# ------------------------------------------------------------- LLM (CEGIS)


GUIDE = """A conversion is a term over the single variable `v` (the producer's Rust value):
  v, v.field, v.0, (a, b), Name { field: term, ... }, (e as T), Some(e), If(pred, a, b),
  integer literals, and the sequence terms Strip(s) (drop leading zeros), Reverse(s),
  Push(s, x) (append x), Init(s) (drop the last element).
It must satisfy, for every value v the producer can return:  c(beta_f(v)) == alpha_g(v)."""


def convert_request(project, state, cx, s: Site, rnd: int):
    from .interface import SYSTEM, c_source_of
    from .llm import Request
    st = state.edges[s.key]
    attempts = "\n".join(f"  `{a['conversion']}` was refuted: {json.dumps(a.get('counterexample'), default=str)}"
                         for a in st.attempts) or "  (none)"
    prompt = f"""Construct a conversion for one data flow of a C-to-Rust migration. The interface contracts are
frozen; only the conversion on this flow is open. Its existence is already established.

{GUIDE}

Flow: {s.describe()}.
Producer value type: {value_type(cx, s)}; consumer parameter type: {want_type(cx, s)}.

Rust types:
{state.types}

Producer contract ({s.producer}):
{state.functions[s.producer].contract.text()}

Consumer contract ({s.consumer}):
{state.functions[s.consumer].contract.text()}

Previous attempts and their counterexamples:
{attempts}

C source of the caller:
{c_source_of(project, s.caller)}

Reply with JSON {{"conversion": "<term over v>", "rationale": "<one sentence>"}}."""
    slug = re.sub(r"[^A-Za-z0-9_]+", "_", s.key)
    return Request(f"convert-{project.name}-{slug}-r{rnd}", prompt, SYSTEM, max_tokens=2000, json=True)


def check_conversion(cx, s: Site, text: str) -> tuple[str, dict | None, str]:
    """('verified' | 'validated' | 'refuted' | 'ill-formed', counterexample, detail) for a candidate text."""
    try:
        term = parse_term(text, cx.structs)
        typecheck(term, value_type(cx, s), want_type(cx, s), cx.structs)
    except (SyntaxError_, dsl.AdapterTypeError, ValueError, KeyError, IndexError) as e:
        return "ill-formed", {"error": str(e)}, str(e)
    model = _Model(cx, s)
    cex = model.refute(term)
    if cex is not None:
        return "refuted", cex, "eq. (2) fails"
    holder = {}

    def done(ok, detail, requirement, adapter, status, **_):
        holder["r"] = (status, detail)
        return None
    _verified(cx, s, model, term, done, "LLM")
    return holder["r"][0], None, holder["r"][1]


def resolve(project, state, client, cache_dir, log=print) -> str:
    """Construct the conversions deterministic construction did not find (sites with status
    `missing`, or a refuted given conversion): ask the LLM, verify each answer by eq. (2),
    and send refutations back with their counterexample. 'done' or 'waiting'."""
    from .checks import Context
    from .interface import _ask_many, _json
    cx = Context(project, state)
    todo = {s.key: s for s in sites(cx)
            if s.key in state.edges and state.edges[s.key].status in ("missing", "refuted")}
    while todo:
        reqs = {}
        for k, s in list(todo.items()):
            st = state.edges[k]
            if len(st.attempts) >= MAX_LLM_ROUNDS:
                state.note(f"conversion for {k}: none found after {len(st.attempts)} LLM round(s)")
                del todo[k]
                continue
            reqs[k] = convert_request(project, state, cx, s, len(st.attempts))
        if not reqs:
            break
        answers = _ask_many(client, list(reqs.values()), cache_dir, state)
        if answers is None:
            return "waiting"
        for k, req in reqs.items():
            st, s = state.edges[k], todo[k]
            try:
                text = str(_json(answers[req.id]).get("conversion", "")).strip()
            except (ValueError, AttributeError):
                text = ""
            status, cex, detail = check_conversion(cx, s, text) if text else ("ill-formed", {"error": "no conversion"}, "")
            if status in ("verified", "validated"):
                st.adapter, st.status, st.requirement = text, status, "adapter"
                log(f"conversion for {k}: `{text}` {status} (LLM, round {len(st.attempts)})")
                state.note(f"conversion for {k}: `{text}` {status}: {detail}")
                del todo[k]
            else:
                st.attempts.append({"conversion": text, "counterexample": cex})
                log(f"conversion for {k}: `{text}` {status}")
    return "done"


# ------------------------------------------------------------- Rust rendering


def rust_type(t) -> str:
    return str(_owned(t))


def rust_expr(t) -> str:
    """Rust rendering of a conversion term; `v` is a `&T`. Raises ValueError outside the
    rendered fragment (arithmetic, predicates other than comparisons)."""
    seq_place = lambda e: f"{_place(e)}.to_vec()" if _is_place(e) else rust_expr(e)
    if _is_place(t):
        return f"{_place(t)}.clone()"
    if isinstance(t, dsl.Const):
        return str(t.value)
    if isinstance(t, dsl.Cast):
        return f"({rust_expr(t.e)} as {t.ty})"
    if isinstance(t, dsl.Tuple):
        return "(" + ", ".join(rust_expr(i) for i in t.items) + ("," if len(t.items) == 1 else "") + ")"
    if isinstance(t, dsl.StructLit):
        return f"{t.name} {{ " + ", ".join(f"{n}: {rust_expr(e)}" for n, e in t.fields) + " }"
    if isinstance(t, dsl.Strip):
        return (f"{{ let s: Vec<_> = {seq_place(t.s)}; let k = s.iter().take_while(|x| **x == 0).count(); "
                f"s[k..].to_vec() }}")
    if isinstance(t, dsl.Reverse):
        return f"{{ let mut s: Vec<_> = {seq_place(t.s)}; s.reverse(); s }}"
    if isinstance(t, dsl.Push):
        return f"{{ let mut s: Vec<_> = {seq_place(t.s)}; s.push({rust_expr(t.x)}); s }}"
    if isinstance(t, dsl.Init):
        return f"{{ let mut s: Vec<_> = {seq_place(t.s)}; s.pop(); s }}"
    if isinstance(t, dsl.SomeT):
        return f"Some({rust_expr(t.e)})"
    if isinstance(t, dsl.NoneT):
        return "None"
    if isinstance(t, dsl.Unit):
        return "()"
    if isinstance(t, dsl.If):
        return f"(if {rust_expr(t.p)} {{ {rust_expr(t.a)} }} else {{ {rust_expr(t.b)} }})"
    if isinstance(t, dsl.Cmp):
        return f"({rust_expr(t.a)} {t.op} {rust_expr(t.b)})"
    raise ValueError(f"no Rust rendering for {dsl.pretty(t)}")


def _is_place(t) -> bool:
    return isinstance(t, dsl.Var) or (isinstance(t, dsl.Field) and _is_place(t.e))


def _place(t) -> str:
    return t.name if isinstance(t, dsl.Var) else f"{_place(t.e)}.{t.index}"


def helper_name(key: str) -> str:
    return "conv_" + re.sub(r"[^A-Za-z0-9]+", "_", key).strip("_")


def rust_helpers(project, state) -> list[dict]:
    """One Rust helper per site with a verified (or bounded-validated) conversion:
    {key, name, source, caller, producer, consumer, rparam, call}."""
    from .checks import Context
    cx = Context(project, state)
    out = []
    for s in sites(cx):
        st = state.edges.get(s.key)
        if st is None or not st.adapter or st.status not in ("verified", "validated"):
            continue
        try:
            term = parse_term(st.adapter, cx.structs)
            have, want = value_type(cx, s), want_type(cx, s)
            ret_t = typecheck(term, have, want, cx.structs)
            body = rust_expr(term)
        except (SyntaxError_, dsl.AdapterTypeError, ValueError, KeyError) as e:
            state.note(f"conversion for {s.key} not inserted: {e}")
            continue
        u = _owned(want) if _seq(want) is not None else strip_ref(want)
        if isinstance(u, RRef):
            u = u.inner
        name = helper_name(s.key)
        src = f"/// conversion on {s.key} ({st.status}): {st.adapter}\nfn {name}(v: &{rust_type(have)}) -> {u} {{ {body} }}"
        borrow = "&" if isinstance(strip_ref(want), (RRef, RSlice)) or isinstance(want, RRef) else ""
        call = (f"pass `{borrow}{name}(&v)` as `{s.rparam}` of {s.consumer}, where v is the value " +
                ("returned by" if s.out is None else f"left in `{s.out}` by") + f" {s.producer}")
        out.append({"key": s.key, "name": name, "source": src, "caller": s.caller, "producer": s.producer,
                    "consumer": s.consumer, "rparam": s.rparam, "call": call, "type": str(ret_t)})
    return out

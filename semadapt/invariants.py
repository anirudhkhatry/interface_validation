"""Loop-invariant vocabulary beyond the basic templates, proposed invariants, and termination.

`summaries.prove` cuts every loop L at its head and runs Houdini over candidate invariants
(see summaries.py). This module adds candidate families, all instantiated from the loop-head
state (head symbols h, entry memory m0, index variables i : u64, integer locals acc):

    overflow bounds   lo·i <= acc <= hi·i       for every element type [lo, hi] of a pointer
                                                parameter (u8: acc <= 255·i, the note's t <= 255i)
    exact prefix sum  acc = Sum(r[0:i])         over 128 bits, no wrap-around (acc sign/zero-extended)
    frame             ∀k. k ∉ [i0, i) ⇒ w[k] = m0_w[k]   (writes so far only between the entry
                                                value i0 of i and i), and ∀k ∉ [i, i0) for a
                                                decreasing index; intervals are unsigned: k ∈ [a, b)
                                                iff k - a <u b - a; with them i0 <= i and i <= i0
    permutation       ∀v. Count(w[0:p], v) = Count(m0_w[0:p], v)   (p an integer parameter; with the
                                                lemma count_store, a swap w[j], w[j+1] preserves it)
    prefix map        ∀k < i. w[k] = F(r[k])    with F read off the loop body: on a back edge the
                                                value stored at w[i] is a term E(r[i]) in which,
                                                after replacing r[i] by x, no loop-head symbol is
                                                left; then F = λx. E (a cast, + constant, ...)
    proposed          predicates of the contract's `invariants` field (DSL text; names are the
                      C parameters and the loop-modified locals at the head, Pre(e) is memory at
                      function entry and Post(e) memory at the loop head). They are candidates
                      like any other: kept only if Houdini proves them inductive, never trusted.

The overflow bounds rest on the lemma `spec.sum_bounds` (lo·n <= Sum(a,o,n) <= hi·n, proved by
induction): with acc = Sum(r[0:i]) and i < n <= ⌊MAX_acc/hi⌋ in D, the step acc + r[i] cannot wrap,
so the exact sum and the bound are both inductive; without such a bound neither is.

Termination (`ranking`). For each loop L the candidates r are bit-vector terms over the head:
    v                      (a loop variable counting down)
    e - v, v - e           v a loop variable, e an integer parameter, a region size, or a guard operand
    e2 - e1 (+ 1), e1 - e2 (+ 1)   the guard e1 < e2 (<=, >, >=, !=) at the head (+ 1 for e1 <= e2)
all in the machine width (wrap-around included). r is a ranking function of L when on every
back edge of L (one iteration, from the head back to it)

    D ∧ Inv_passed ∧ Inv_L(h) ∧ pc  ⇒  r(h') <u r(h)

with Inv the Houdini invariants and pc the path condition (it contains the guard and the
body's branches; UB paths are not back edges). <u is well-founded on [0, 2^w), so no
execution iterates L forever; `I ∧ Guard ⇒ r >= 0` is implicit in the unsigned order. The
function terminates (on every input in D whose execution has no undefined behaviour) when every
loop has a ranking function, every callee with a loop has a summary that terminates, and no
function involved is recursive or uses goto. Otherwise `terminates` stays an assumption
(`checks.model_assumptions`).
"""
from __future__ import annotations

import z3

from . import spec
from .values import IntV, PtrV


def _ints(head):
    return [(k, t) for k, t in head if not k.startswith("mem:") and z3.is_bv(t)]


def _ptrs(inputs):
    return [(n, v) for n, v in inputs.args.items()
            if isinstance(v, PtrV) and v.region in inputs.mem and v.region in inputs.regions]


def _ext(t, signed):
    return (z3.SignExt if signed else z3.ZeroExt)(spec.WIDE - t.size(), t)


def _arrays_read(t) -> set:
    """Names of the arrays selected from in `t`."""
    todo, seen, out = [t], set(), set()
    while todo:
        x = todo.pop()
        if x.get_id() in seen or not z3.is_app(x):
            continue
        seen.add(x.get_id())
        if z3.is_select(x) and z3.is_const(x.arg(0)):
            out.add(x.arg(0).decl().name())
        todo.extend(x.children())
    return out


def _written(head, backs) -> set:
    """Regions some back edge of the loop writes."""
    return {k[4:] for k, t in head if k.startswith("mem:")
            for vec in backs if not dict(vec).get(k, t).eq(t)}


def overflow_bounds(head, signs: dict, inputs, backs=None) -> list:
    """lo·i <= acc <= hi·i, and acc = Sum(r[0:i]) exactly (see the module docstring). An
    accumulator is an integer whose update acc' - acc on some back edge reads memory; an index
    p@off (a pointer walking its region) is paired only with p's own region."""
    out = []
    idx = [(k, t) for k, t in _ints(head) if t.size() == 64]
    hm = {k[4:]: t for k, t in head if k.startswith("mem:")}
    for ka, ta in _ints(head):
        if ka not in signs or ta.size() > 64 or ka.endswith("@off"):
            continue
        read = set()
        for vec in backs or []:
            if ka in dict(vec):
                read |= _arrays_read(z3.simplify(dict(vec)[ka] - ta))
        if backs is not None and not read:
            continue
        ea = _ext(ta, signs[ka])
        for ki, ti in idx:
            if ki == ka:
                continue
            fams = {}
            for pn, pv in _ptrs(inputs):
                if ki.endswith("@off") and ki[:-4] != pn:
                    continue
                arrs = {a.decl().name() for a in (inputs.mem[pv.region], hm.get(pv.region)) if a is not None}
                if backs is not None and not arrs & read:
                    continue
                info = inputs.regions[pv.region]
                fam = spec.family(info.elem.bits, info.elem.signed)
                fams.setdefault((fam.bits, fam.signed), fam)
                out.append((f"{ka} = Sum({pn}[0:{ki}])", ea == fam.sum(inputs.mem[pv.region], pv.off, ti)))
            for fam in fams.values():
                hi, lo = fam.hi_times(ti), fam.lo_times(ti)
                if fam.signed or fam.bits < 64:      # hi·i < 2^127: a signed comparison is exact
                    out.append((f"{ka} <= {fam.hi}*{ki}", ea <= hi))
                elif not signs[ka]:
                    out.append((f"{ka} <= {fam.hi}*{ki}", z3.ULE(ea, hi)))
                if fam.signed:
                    out.append((f"{fam.lo}*{ki} <= {ka}", lo <= ea))
                elif signs[ka]:
                    out.append((f"0 <= {ka}", ea >= 0))
    return out


def frames(head, first_entry, inputs, backs) -> list:
    """∀k ∉ [i0, i). w[k] = m0[k] and ∀k ∉ [i, i0). w[k] = m0[k] for an index i entered as i0."""
    if not first_entry:
        return []
    at = dict(first_entry)
    out = []
    k = z3.BitVec("inv!k", 64)
    wr = _written(head, backs)
    mems = [(kk[4:], t) for kk, t in head if kk.startswith("mem:") and kk[4:] in inputs.mem and kk[4:] in wr]
    for ki, ti in _ints(head):
        i0 = at.get(ki)
        if ti.size() != 64 or i0 is None or i0.eq(ti) or z3.is_bv_value(z3.simplify(i0)):
            continue                     # (from a constant start, the suffix frame w[i:] covers it)
        out += [(f"{ki}@entry <= {ki}", z3.ULE(i0, ti)), (f"{ki} <= {ki}@entry", z3.ULE(ti, i0))]
        for w, tw in mems:
            if inputs.mem[w].sort() != tw.sort():
                continue
            m0 = inputs.mem[w]
            out.append((f"{w} unchanged outside [{ki}@entry, {ki})",
                        z3.ForAll([k], z3.Or(z3.ULT(k - i0, ti - i0), tw[k] == m0[k]))))
            out.append((f"{w} unchanged outside [{ki}, {ki}@entry)",
                        z3.ForAll([k], z3.Or(z3.ULT(k - ti, i0 - ti), tw[k] == m0[k]))))
    return out


def multisets(head, inputs, backs) -> list:
    """∀v. Count(w[0:p], v) = Count(m0_w[0:p], v): the loop permutes w[0:p] (p an integer parameter)."""
    out = []
    wr = _written(head, backs)
    hm = {k[4:]: t for k, t in head if k.startswith("mem:") and k[4:] in wr}
    ns = [(n, v.term) for n, v in inputs.args.items() if isinstance(v, IntV) and v.bits == 64]
    for pn, pv in _ptrs(inputs):
        w = pv.region
        if w not in hm:
            continue
        info = inputs.regions[w]
        fam = spec.family(info.elem.bits, info.elem.signed)
        v = z3.BitVec("inv!v", fam.bits)
        for nn, nt in ns:
            now, before = fam.count(hm[w], pv.off, nt, v), fam.count(inputs.mem[w], pv.off, nt, v)
            out.append((f"{pn}[0:{nn}] is a permutation of its entry value",
                        z3.ForAll([v], now == before, patterns=[now, before])))
    return out


def _consts(t) -> set:
    seen, out, todo = set(), set(), [t]
    while todo:
        x = todo.pop()
        if x.get_id() in seen:
            continue
        seen.add(x.get_id())
        if z3.is_const(x) and x.decl().kind() == z3.Z3_OP_UNINTERPRETED:
            out.add(x.decl().name())
        elif z3.is_app(x):
            todo.extend(x.children())
    return out


def prefix_maps(head, backs: list, inputs) -> list:
    """∀k < i. w[k] = F(r[k]), F read off the value stored at w[i] on each back edge."""
    out = []
    hm = {k[4:]: t for k, t in head if k.startswith("mem:")}
    heads = {t.decl().name() for _, t in head if z3.is_const(t)}
    idx = [(k, t) for k, t in _ints(head) if t.size() == 64]
    k = z3.BitVec("inv!k", 64)
    for vec in backs:
        after = dict(vec)
        for w, tw in hm.items():
            if w not in inputs.mem or ("mem:" + w) not in after:
                continue
            for ki, ti in idx:
                e = z3.simplify(z3.Select(after["mem:" + w], ti))
                if e.eq(z3.simplify(z3.Select(tw, ti))):
                    continue                       # w[i] not written on this edge
                for pn, pv in _ptrs(inputs):
                    r = pv.region
                    if r == w:
                        continue
                    at = z3.simplify(pv.off + ti)
                    x = z3.Const("inv!x", inputs.mem[r].range())
                    arrs = [inputs.mem[r]] + ([hm[r]] if r in hm else [])
                    f = z3.substitute(e, *[(z3.Select(a, at), x) for a in arrs])
                    cs = _consts(f)
                    if "inv!x" not in cs or cs & heads:
                        continue
                    fk = z3.substitute(f, (x, inputs.mem[r][pv.off + k]))
                    text = str(f).replace("inv!x", "x").replace("\n", " ")
                    out.append((f"{w}[0:{ki}] = F({pn}[0:{ki}]), F(x) = {text}",
                                z3.ForAll([k], z3.Implies(z3.ULT(k, ti), tw[k] == fk))))
    return out


def proposed(texts: list, head, locals_: dict, inputs) -> tuple[list, dict]:
    """Candidates from the contract's `invariants` (parsed DSL predicates) at one loop head.
    Returns ([(name, formula)], {text: reason it could not be evaluated})."""
    from .cfront import CInputs
    from .semantics import TermEval
    out, bad = [], {}
    post = dict(inputs.mem)
    post.update({k[4:]: t for k, t in head if k.startswith("mem:")})
    args = dict(inputs.args)
    args.update(locals_)
    inp = CInputs(inputs.fn, args, inputs.mem, inputs.regions, [], inputs.tag)
    for text, term in texts:
        try:
            ev = TermEval(inp, None, pre_mem=inputs.mem, post_mem=post)
            f = ev.pred(term, None)
            out.append((f"proposed: {text}", z3.And(f, ev.side_condition())))
        except Exception as e:      # an ill-formed proposal is dropped, never trusted
            bad[text] = f"{type(e).__name__}: {e}"
    return out, bad


def _par(text: str) -> str:
    return text if text.isidentifier() else f"({text})"


def ranking_candidates(head, guard, inputs, sizes=True) -> list:
    """[(text, bit-vector term over the head)] in the order tried: parameter / size minus a loop
    variable and the variable itself first (their VCs are cheap), then the guard's differences."""
    ints = _ints(head)
    out = []
    bounds = [(n, v.term) for n, v in inputs.args.items() if isinstance(v, IntV)]
    if sizes:
        bounds += [(f"size({pn})", inputs.regions[pv.region].size) for pn, pv in _ptrs(inputs)]
    for k, t in ints:
        for name, e in bounds:
            if e.size() == t.size() and not e.eq(t):
                out += [(f"{name} - {k}", e - t), (f"{k} - {name}", t - e)]
        out.append((k, t))
    if len(guard) == 2:
        (t1, e1), (t2, e2) = guard
        if e1.bits == e2.bits:
            out += [(f"{t2} - {_par(t1)}", e2.term - e1.term), (f"{t1} - {_par(t2)}", e1.term - e2.term),
                    (f"{t2} - {_par(t1)} + 1", e2.term - e1.term + 1), (f"{t1} - {_par(t2)} + 1", e1.term - e2.term + 1)]
    for k, t in ints:
        for text, e in guard:
            if e.bits == t.size() and not e.term.eq(t):
                out += [(f"{_par(text)} - {k}", e.term - t), (f"{k} - {_par(text)}", t - e.term)]
    return out

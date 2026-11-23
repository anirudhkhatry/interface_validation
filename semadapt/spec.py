"""Spec vocabulary over memory segments, with lemmas proved by explicit induction.

A sequence is a segment `(a, o, n)` of a z3 array `a : BV64 -> BV(w)`: the elements
a[o], ..., a[o+n-1]. The spec functions are defined structurally from the left:

    Sum(a, o, n)      = 0                        if n = 0
                      = ext(a[o]) + Sum(a, o+1, n-1)        (ext: sign/zero-extend to 128 bits)
    LZ(a, o, n)       = 0                        if n = 0 or a[o] != 0
                      = 1 + LZ(a, o+1, n-1)      otherwise   (number of leading zeros)
    Count(a, o, n, v) = 0                        if n = 0
                      = [a[o] = v] + Count(a, o+1, n-1, v)

Bounds (lemma `sum_bounds`, for the overflow-bound loop templates): with [lo, hi] the range of
the element type, lo·n <= Sum(a, o, n) <= hi·n over 128 bits (signed comparison for signed
elements, unsigned for unsigned ones; no product wraps).

so that `Strip(a, o, n) = (a, o + LZ, n - LZ)` (leading zeros removed) is again a segment.

Two encodings, chosen by the caller's bound N:

* **bounded** (N an int): an exact closed form for n <= N, e.g. Sum = Σ_{j<N} [j < n]·ext(a[o+j]).
  The bounded checks only see segments of at most N elements, so nothing else is needed.
* **unbounded** (N = None): an application of an uninterpreted function. Its meaning comes
  from lemma instances (`instances`), never from a recursive definition inside a query:
  z3's recursive-function unfolding with symbolic bit-vector lengths does not find the
  instances these proofs need (measured), while explicit instances keep each query
  quantifier-free apart from sequence equalities.

Lemmas. z3 does not do induction. Each lemma P(n) := ∀a, o. P(a, o, n) is proved by induction
on the length n ∈ [0, 2^64 - 1]: a base case P(a, o, 0) and a step case
P(a, o+1, n) ⇒ P(a, o, n+1) for n ≠ 2^64 - 1, each one z3 query over the definitional
equations instantiated at the points the step touches (the note's "Sum(d[0:i+1]) =
Sum(d[0:i]) + d[i]"). Since a, o are arbitrary in the step, the instance at o+1 is an
instance of P(n), so the step proves P(n) ⇒ P(n+1). A lemma is used only after all its
obligations are proved (`proved`), and `lemma_report` lists them.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import z3

BV64 = z3.BitVecSort(64)
WIDE = 128                       # Sum is exact: n < 2^64 elements of at most 64 bits fit in 128 bits
MAX = z3.BitVecVal(2 ** 64 - 1, 64)
Z = z3.BitVecVal(0, 64)


class Family:
    """The spec functions for one element type (width, signedness)."""

    def __init__(self, bits: int, signed: bool):
        self.bits, self.signed = bits, signed
        tag = f"{'i' if signed else 'u'}{bits}"
        self.A = z3.ArraySort(BV64, z3.BitVecSort(bits))
        self.sum = z3.Function(f"Sum!{tag}", self.A, BV64, BV64, z3.BitVecSort(WIDE))
        self.lz = z3.Function(f"LZ!{tag}", self.A, BV64, BV64, BV64)
        self.count = z3.Function(f"Count!{tag}", self.A, BV64, BV64, z3.BitVecSort(bits), BV64)

    def ext(self, x):
        return (z3.SignExt if self.signed else z3.ZeroExt)(WIDE - self.bits, x)

    @property
    def lo(self) -> int:
        return -2 ** (self.bits - 1) if self.signed else 0

    @property
    def hi(self) -> int:
        return 2 ** (self.bits - 1) - 1 if self.signed else 2 ** self.bits - 1

    def hi_times(self, n):
        """hi·n over 128 bits for a 64-bit n, as (n << b) - n with hi = 2^b - 1 (shift and subtract:
        a bit-blasted multiplier makes the induction step intractable)."""
        nn = z3.ZeroExt(WIDE - 64, n)
        return (nn << (self.bits - 1 if self.signed else self.bits)) - nn

    def lo_times(self, n):
        """lo·n over 128 bits: -(n << (b-1)) for a signed family, 0 for an unsigned one."""
        if not self.signed:
            return z3.BitVecVal(0, WIDE)
        return -(z3.ZeroExt(WIDE - 64, n) << (self.bits - 1))

    def bounded(self, t, n):
        """lo·n <= t <= hi·n over 128 bits, n a 64-bit count: signed comparison for a signed
        family (|lo·n| <= 2^127), unsigned for an unsigned one (hi·n < 2^128), so no product wraps."""
        lo, hi = self.lo_times(n), self.hi_times(n)
        if self.signed:
            return z3.And(lo <= t, t <= hi)
        return z3.ULE(t, hi)

    # definitional equations (used only inside lemma proofs)
    def d_sum(self, a, o, n):
        return self.sum(a, o, n) == z3.If(n == 0, z3.BitVecVal(0, WIDE), self.ext(a[o]) + self.sum(a, o + 1, n - 1))

    def d_lz(self, a, o, n):
        return self.lz(a, o, n) == z3.If(z3.Or(n == 0, a[o] != 0), Z, 1 + self.lz(a, o + 1, n - 1))

    def d_count(self, a, o, n, v):
        return self.count(a, o, n, v) == z3.If(n == 0, Z, z3.If(a[o] == v, z3.BitVecVal(1, 64), Z)
                                                + self.count(a, o + 1, n - 1, v))

    # bounded closed forms, exact for n <= N
    def sum_b(self, a, o, n, N):
        return sum((z3.If(z3.ULT(z3.BitVecVal(j, 64), n), self.ext(a[o + j]), z3.BitVecVal(0, WIDE))
                    for j in range(N)), z3.BitVecVal(0, WIDE))

    def lz_b(self, a, o, n, N):
        r = z3.BitVecVal(N, 64)
        for j in reversed(range(N)):           # first j with j = n or a[o+j] != 0
            r = z3.If(z3.Or(z3.BitVecVal(j, 64) == n, a[o + j] != 0), z3.BitVecVal(j, 64), r)
        return z3.If(z3.ULE(r, n), r, n)

    def count_b(self, a, o, n, v, N):
        return sum((z3.If(z3.And(z3.ULT(z3.BitVecVal(j, 64), n), a[o + j] == v), z3.BitVecVal(1, 64), Z)
                    for j in range(N)), Z)


_FAMILIES: dict = {}


def family(bits: int, signed: bool) -> Family:
    key = (bits, signed)
    if key not in _FAMILIES:
        _FAMILIES[key] = Family(bits, signed)
    return _FAMILIES[key]


def family_of_app(t) -> tuple[Family, str] | None:
    """(family, 'sum' | 'lz' | 'count') if `t` applies a spec function."""
    if not z3.is_app(t):
        return None
    d = t.decl()
    for fam in _FAMILIES.values():
        for kind in ("sum", "lz", "count"):
            if d.eq(getattr(fam, kind)):
                return fam, kind
    return None


# ------------------------------------------------------------------ term builders (TermEval)


def seq_sum(seq, N):
    """Sum of a SeqV as a 128-bit signed term (exact)."""
    fam = family(seq.elem_bits, seq.elem_signed)
    return fam.sum_b(seq.arr, seq.off, seq.len, N) if N is not None else fam.sum(seq.arr, seq.off, seq.len)


def seq_lz(seq, N):
    fam = family(seq.elem_bits, seq.elem_signed)
    return fam.lz_b(seq.arr, seq.off, seq.len, N) if N is not None else fam.lz(seq.arr, seq.off, seq.len)


def seq_count(seq, v, N):
    fam = family(seq.elem_bits, seq.elem_signed)
    return (fam.count_b(seq.arr, seq.off, seq.len, v, N) if N is not None
            else fam.count(seq.arr, seq.off, seq.len, v))


# ------------------------------------------------------------------ lemmas


@dataclass
class Lemma:
    name: str
    statement: str
    obligations: list                  # [(label, hyps, goal)]
    proved: bool | None = None         # None: not attempted
    failed: list = field(default_factory=list)

    def prove(self, timeout_ms: int = 20000) -> bool:
        if self.proved is None:
            self.failed = []
            for label, hyps, goal in self.obligations:
                s = z3.Solver()
                s.set("timeout", timeout_ms)
                s.add(*hyps, z3.Not(goal))
                if s.check() != z3.unsat:
                    self.failed.append(label)
            self.proved = not self.failed
        return self.proved


def _lemmas(fam: Family) -> dict:
    a, b = z3.Const("L!a", fam.A), z3.Const("L!b", fam.A)
    o, o2, n, k0 = (z3.BitVec(f"L!{x}", 64) for x in ("o", "o2", "n", "k0"))
    v = z3.BitVec("L!v", fam.bits)
    n1 = n + 1
    step = n != MAX
    S, LZ, C, ext = fam.sum, fam.lz, fam.count, fam.ext
    out = {}

    # snoc: Sum(a,o,n+1) = Sum(a,o,n) + a[o+n]      (the prefix-sum loop step)
    sn = lambda o_, n_: z3.Implies(n_ != MAX, S(a, o_, n_ + 1) == S(a, o_, n_) + ext(a[o_ + n_]))
    out["sum_snoc"] = Lemma("sum_snoc", "Sum(a, o, n+1) = Sum(a, o, n) + a[o+n]", [
        ("base", [fam.d_sum(a, o, Z + 1), fam.d_sum(a, o + 1, Z), fam.d_sum(a, o, Z)], sn(o, Z)),
        ("step", [step, n1 != MAX, sn(o + 1, n), fam.d_sum(a, o, n + 2), fam.d_sum(a, o, n1)], sn(o, n1))])

    # LZ(a,o,n) <= n        (Strip is a well-formed segment)
    lb = lambda o_, n_: z3.ULE(LZ(a, o_, n_), n_)
    out["lz_bound"] = Lemma("lz_bound", "LZ(a, o, n) <= n", [
        ("base", [fam.d_lz(a, o, Z)], lb(o, Z)),
        ("step", [step, lb(o + 1, n), fam.d_lz(a, o, n1)], lb(o, n1))])

    # Sum(Strip(s)) = Sum(s)       (the note's lemma: leading zeros do not change the sum)
    def st(o_, n_):
        L = LZ(a, o_, n_)
        return S(a, o_ + L, n_ - L) == S(a, o_, n_)
    L0 = LZ(a, o, Z)
    out["sum_strip"] = Lemma("sum_strip", "Sum(a, o + LZ(a,o,n), n - LZ(a,o,n)) = Sum(a, o, n)", [
        ("base", [fam.d_lz(a, o, Z), fam.d_sum(a, o, Z), fam.d_sum(a, o + L0, Z - L0)], st(o, Z)),
        ("step", [step, st(o + 1, n), fam.d_lz(a, o, n1), fam.d_sum(a, o, n1)], st(o, n1))])

    # congruence: equal segments have equal sums / counts. E(o,o2,n) := ∀k < n. a[o+k] = b[o2+k].
    # Step chain: E(o,o2,n+1) ⇒ E(o+1,o2+1,n) (shift, for an arbitrary k0) ⇒ IH; and a[o] = b[o2] (head).
    body = lambda kk, oa, ob, nn: z3.Implies(z3.ULT(kk, nn), a[oa + kk] == b[ob + kk])
    kq = z3.BitVec("L!k", 64)
    E = lambda oa, ob, nn: z3.ForAll([kq], body(kq, oa, ob, nn))
    shift = ("step: shift", [step, body(k0 + 1, o, o2, n1)], body(k0, o + 1, o2 + 1, n))
    head = ("step: head", [step, E(o, o2, n1)], a[o] == b[o2])
    out["sum_cong"] = Lemma("sum_cong", "(∀k < n. a[o+k] = b[o2+k]) ⇒ Sum(a, o, n) = Sum(b, o2, n)", [
        ("base", [fam.d_sum(a, o, Z), fam.d_sum(b, o2, Z)], S(a, o, Z) == S(b, o2, Z)),
        shift, head,
        ("step: combine", [step, S(a, o + 1, n) == S(b, o2 + 1, n), a[o] == b[o2],
                           fam.d_sum(a, o, n1), fam.d_sum(b, o2, n1)], S(a, o, n1) == S(b, o2, n1))])

    # bounds: lo·n <= Sum(a,o,n) <= hi·n for the element range [lo, hi]   (the overflow-bound templates)
    bd = lambda o_, n_: fam.bounded(S(a, o_, n_), n_)
    out["sum_bounds"] = Lemma("sum_bounds", f"{fam.lo}·n <= Sum(a, o, n) <= {fam.hi}·n", [
        ("base", [fam.d_sum(a, o, Z)], bd(o, Z)),
        ("step", [step, bd(o + 1, n), fam.d_sum(a, o, n1)], bd(o, n1))])

    csn = lambda o_, n_: z3.Implies(n_ != MAX, C(a, o_, n_ + 1, v) == C(a, o_, n_, v)
                                    + z3.If(a[o_ + n_] == v, z3.BitVecVal(1, 64), Z))
    out["count_snoc"] = Lemma("count_snoc", "Count(a, o, n+1, v) = Count(a, o, n, v) + [a[o+n] = v]", [
        ("base", [fam.d_count(a, o, Z + 1, v), fam.d_count(a, o + 1, Z, v), fam.d_count(a, o, Z, v)], csn(o, Z)),
        ("step", [step, n1 != MAX, csn(o + 1, n), fam.d_count(a, o, n + 2, v), fam.d_count(a, o, n1, v)],
         csn(o, n1))])
    # store: Count(a[p := x], o, n, v) = Count(a, o, n, v) - [a[p] = v] + [x = v] if p ∈ [o, o+n), else unchanged
    pq, xq = z3.BitVec("L!p", 64), z3.BitVec("L!x", fam.bits)
    one = z3.BitVecVal(1, 64)
    ind = lambda c: z3.If(c, one, Z)
    st_a = z3.Store(a, pq, xq)

    def cs(o_, n_):
        return z3.If(z3.ULT(pq - o_, n_), C(st_a, o_, n_, v) == C(a, o_, n_, v) - ind(a[pq] == v) + ind(xq == v),
                     C(st_a, o_, n_, v) == C(a, o_, n_, v))
    out["count_store"] = Lemma("count_store", "Count(a[p := x], o, n, v) = Count(a, o, n, v) - [a[p] = v] + [x = v] "
                               "if p - o < n, else Count(a, o, n, v)", [
        ("base", [fam.d_count(a, o, Z, v), fam.d_count(st_a, o, Z, v)], cs(o, Z)),
        ("step", [step, cs(o + 1, n), fam.d_count(a, o, n1, v), fam.d_count(st_a, o, n1, v)], cs(o, n1))])
    out["count_cong"] = Lemma("count_cong", "(∀k < n. a[o+k] = b[o2+k]) ⇒ Count(a, o, n, v) = Count(b, o2, n, v)", [
        ("base", [fam.d_count(a, o, Z, v), fam.d_count(b, o2, Z, v)], C(a, o, Z, v) == C(b, o2, Z, v)),
        shift, head,
        ("step: combine", [step, C(a, o + 1, n, v) == C(b, o2 + 1, n, v), a[o] == b[o2],
                           fam.d_count(a, o, n1, v), fam.d_count(b, o2, n1, v)],
         C(a, o, n1, v) == C(b, o2, n1, v))])
    return out


_LEMMAS: dict = {}


def lemmas(fam: Family) -> dict:
    key = (fam.bits, fam.signed)
    if key not in _LEMMAS:
        _LEMMAS[key] = _lemmas(fam)
    return _LEMMAS[key]


def lemma_report() -> list[tuple]:
    """(element type, lemma, statement, proved, failed obligations) for every lemma attempted."""
    out = []
    for (bits, signed), ls in sorted(_LEMMAS.items()):
        for l in ls.values():
            if l.proved is not None:
                out.append((f"{'i' if signed else 'u'}{bits}", l.name, l.statement, l.proved, l.failed))
    return out


# ------------------------------------------------------------------ instantiation


def _apps(fs) -> list:
    """Ground applications of spec functions inside the formulas `fs` (deduplicated)."""
    seen, out, todo = set(), [], list(fs)
    while todo:
        t = todo.pop()
        if not z3.is_app(t) or t.get_id() in seen:
            continue
        seen.add(t.get_id())
        if z3.is_quantifier(t):
            continue
        if family_of_app(t) is not None and not any(z3.is_var(c) for c in t.children()):
            out.append(t)
        todo.extend(t.children())
    return out


def instances(fs, rounds: int = 2) -> list:
    """Instances of the proved lemmas at the spec-function terms occurring in `fs`.

    Round 1 adds `Strip` facts (new Sum terms Sum(a, o+LZ, n-LZ)) and unfolds one store of
    each chain of stores under Count(a[p := x][q := y], ...) (count_store); later rounds see the new terms.
    Per term: base (n = 0 ⇒ 0), the snoc step below the term (n ≠ 0 ⇒ Sum(a,o,n) =
    Sum(a,o,n-1) + a[o+n-1]), and for every pair of same-family terms the congruence."""
    out, done = [], set()
    fs = list(fs)
    for _ in range(rounds):
        apps = [t for t in _apps(fs + out) if t.get_id() not in done]
        if not apps:
            break
        for t in apps:
            done.add(t.get_id())
            fam, kind = family_of_app(t)
            L = lemmas(fam)
            a, o, n = t.arg(0), t.arg(1), t.arg(2)
            if kind == "lz":
                if L["lz_bound"].prove():
                    out.append(z3.ULE(t, n))
                if L["sum_strip"].prove():
                    out.append(fam.sum(a, z3.simplify(o + t), z3.simplify(n - t)) == fam.sum(a, o, n))
            elif kind == "sum":
                out.append(z3.Implies(n == 0, t == z3.BitVecVal(0, WIDE)))
                if L["sum_snoc"].prove():
                    m = z3.simplify(n - 1)
                    out.append(z3.Implies(n != 0, t == fam.sum(a, o, m) + fam.ext(a[z3.simplify(o + m)])))
                if L["sum_bounds"].prove():
                    out.append(fam.bounded(t, n))
            elif kind == "count":
                v = t.arg(3)
                out.append(z3.Implies(n == 0, t == Z))
                cur, arr = t, a
                while z3.is_store(arr) and L["count_store"].prove():     # the whole chain of stores
                    b, p, x = arr.arg(0), arr.arg(1), arr.arg(2)
                    one = z3.BitVecVal(1, 64)
                    rest = fam.count(b, o, n, v)
                    out.append(z3.If(z3.ULT(p - o, n), cur == rest - z3.If(b[p] == v, one, Z) + z3.If(x == v, one, Z),
                                     cur == rest))
                    cur, arr = rest, b
                if L["count_snoc"].prove():
                    m = z3.simplify(n - 1)
                    out.append(z3.Implies(n != 0, t == fam.count(a, o, m, v)
                                          + z3.If(a[z3.simplify(o + m)] == v, z3.BitVecVal(1, 64), Z)))
        apps_all = _apps(fs + out)
        for i, t1 in enumerate(apps_all):
            f1 = family_of_app(t1)
            if f1[1] == "lz":
                continue
            for t2 in apps_all[i + 1:]:
                f2 = family_of_app(t2)
                if f2[0] is not f1[0] or f2[1] != f1[1] or t1.eq(t2):
                    continue
                if f1[1] == "count" and not t1.arg(3).eq(t2.arg(3)):
                    continue
                key = ("cong", t1.get_id(), t2.get_id())
                if key in done or not lemmas(f1[0])[f"{f1[1]}_cong"].prove():
                    continue
                done.add(key)
                k = z3.BitVec("cong!k", 64)
                a1, o1, n1, a2, o2, n2 = t1.arg(0), t1.arg(1), t1.arg(2), t2.arg(0), t2.arg(1), t2.arg(2)
                same = z3.And(n1 == n2, z3.ForAll([k], z3.Implies(z3.ULT(k, n1), a1[o1 + k] == a2[o2 + k])))
                out.append(z3.Implies(same, t1 == t2))
    return out

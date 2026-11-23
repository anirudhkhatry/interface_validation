"""Differential tests of semadapt/cbmc/spec_helpers.h (CBMC back end, workstream W1-spec).

Two independent checks, for every helper and every element type u8 .. i64:

1. **gcc vs the z3 semantics** (exhaustive on a grid). The expected outputs are computed by
   evaluating the DSL terms (`Sum(s)`, `Strip(s)`, `Count(s, v)`, `Reverse(s)`, `Push(s, x)`,
   `Init(s)`, `s == t`, `Set(s) == Set(t)`, `Sorted(s) == Sorted(t)`, `Sorted(s) == t`,
   `Sorted(s) == s`) with `semantics.TermEval` on z3 sequences whose elements are symbolic
   (one formula per length), then substituting every concrete input of the grid. The C helpers
   run on the same inputs (gcc, with -fsanitize=address,undefined, inputs in exact-size heap
   buffers, NULL for empty ones) and print their results; both token lists must agree.
   Grid: unary terms on all sequences of length 0..4 over 5 values per type (0, 1, -1, max, min
   for signed types; 0, 1, 2, max-1, max for unsigned ones); binary terms on all pairs of
   sequences of length 0..3 over two value triples per type.

2. **CBMC vs naive specifications** (all inputs of length <= 6, 5 for the multiset helpers; all values): one harness per
   helper and type asserts that the helper equals a naive reference (the structural recursive
   definitions of spec.py, pairwise order for sortedness, soundness via a nondet value v and
   completeness via nondet permutations for multisets,
   universally quantified characterisations via nondet indices for the copies and views),
   with --bounds-check --pointer-check --signed-overflow-check and --unwinding-assertions.

`python3 tests/test_cbmc_spec.py --measure [--bound K]` prints the CBMC time per helper and type
(environment SA_CBMC_SOLVER=cadical forces a SAT solver for every proof).
"""
from __future__ import annotations

import itertools
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
import z3

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from semadapt import dsl  # noqa: E402
from semadapt.semantics import TermEval  # noqa: E402
from semadapt.values import IntV, SeqV  # noqa: E402

HEADER_DIR = ROOT / "semadapt" / "cbmc"
TYPES = [("u8", 8, False), ("i8", 8, True), ("u16", 16, False), ("i16", 16, True),
         ("u32", 32, False), ("i32", 32, True), ("u64", 64, False), ("i64", 64, True)]
CTYPE = {t: f"{'' if s else 'u'}int{b}_t" for t, b, s in TYPES}
UNARY_MAX = 4          # unary grid: lengths 0..4
BINARY_MAX = 3         # binary grid: lengths 0..3 (each side)
CBMC_BOUND = 6         # CBMC proofs: lengths 0..6 ...
CBMC_BOUND_OF = {"mset_eq": 5, "sorted_eq": 5}     # ... except these (cost grows ~6x per element)
CADICAL = {"mset_eq", "sorted_eq"}                # faster than the default SAT solver on these
HELPERS = ["lz", "sum", "count", "seq_eq", "set_eq", "mset_eq", "sorted", "sorted_eq",
           "strip", "init", "reverse", "push"]


def lo_hi(bits, signed):
    return (-2 ** (bits - 1), 2 ** (bits - 1) - 1) if signed else (0, 2 ** bits - 1)


def unary_values(bits, signed):
    lo, hi = lo_hi(bits, signed)
    return [0, 1, -1, hi, lo] if signed else [0, 1, 2, hi - 1, hi]


def binary_value_sets(bits, signed):
    lo, hi = lo_hi(bits, signed)
    return [[0, 1, hi], [lo, -1, 0]] if signed else [[0, 1, hi], [1, hi - 1, hi]]


def seqs(vals, maxlen):
    return [list(x) for n in range(maxlen + 1) for x in itertools.product(vals, repeat=n)]


# ----------------------------------------------------------------------------- z3 oracle


def _mkseq(elems, bits, signed, off):
    """A segment (a, off, len(elems)) of an array that holds 1 elsewhere and 0 right after the
    segment (so reads outside the segment would show)."""
    a = z3.K(z3.BitVecSort(64), z3.BitVecVal(1, bits))
    for i, x in enumerate(elems):
        a = z3.Store(a, z3.BitVecVal(off + i, 64), x)
    a = z3.Store(a, z3.BitVecVal(off + len(elems), 64), z3.BitVecVal(0, bits))
    return SeqV(a, z3.BitVecVal(off, 64), z3.BitVecVal(len(elems), 64), bits, signed)


class Packed:
    """A list of z3 terms (bit-vectors and Booleans) packed into one bit-vector, so that one
    substitute + simplify evaluates all of them."""

    def __init__(self, terms):
        self.widths, parts = [], []
        for t in terms:
            if z3.is_bool(t):
                t = z3.If(t, z3.BitVecVal(1, 1), z3.BitVecVal(0, 1))
            self.widths.append(t.size())
            parts.append(t)
        self.term = z3.simplify(z3.Concat(parts) if len(parts) > 1 else parts[0])

    def eval(self, sub):
        r = z3.simplify(z3.substitute(self.term, *sub)) if sub else self.term
        assert z3.is_bv_value(r), r
        v, out = r.as_long(), []
        for w in reversed(self.widths):
            out.append(v & ((1 << w) - 1))
            v >>= w
        return out[::-1]


def _signed(v, bits):
    return v - (1 << bits) if v >> (bits - 1) else v


def _elem(v, bits, signed):
    return _signed(v, bits) if signed else v


def _eval(te, t):
    return te.pred(t, None) if isinstance(t, dsl.Pred) else te.ev(t, None)


def _seq_terms(sv, maxlen):
    return [sv.len] + [sv.at(z3.BitVecVal(i, 64)) for i in range(maxlen)]


def _seq_tokens(vals, bits, signed):
    """(len, e0, ..., e_{maxlen-1}) -> tokens: len and the first len elements."""
    n = vals[0]
    return [str(n)] + [str(_elem(x, bits, signed)) for x in vals[1:1 + n]]


def unary_expected(tname, bits, signed):
    """For every sequence of the unary grid: the expected token list (same format as the C
    program's `U` lines), computed from the DSL semantics."""
    vals = unary_values(bits, signed)
    s, v, x = dsl.Var("s"), dsl.Var("v"), dsl.Var("x")
    OFF, N = 3, UNARY_MAX + 2
    out = []
    for n in range(UNARY_MAX + 1):
        X = [z3.BitVec(f"x{i}", bits) for i in range(n)]
        V, Xp = z3.BitVec("v", bits), z3.BitVec("xp", bits)
        sv = _mkseq(X, bits, signed, OFF)
        te = TermEval(SimpleNamespace(args={"s": sv, "v": IntV(V, bits, signed), "x": IntV(Xp, bits, signed)},
                                      regions={}, mem={}), N)
        strip = _eval(te, dsl.Strip(s))
        init = _eval(te, dsl.Init(s))
        rev = _eval(te, dsl.Reverse(s))
        base = Packed([_eval(te, dsl.SumOf(s)).term,
                       _eval(te, dsl.Cmp("==", dsl.SortedOf(s), s)),
                       strip.off - sv.off, *_seq_terms(strip, n),
                       init.off - sv.off, *_seq_terms(init, n),
                       *_seq_terms(rev, n)])
        cnt = Packed([_eval(te, dsl.CountOf(s, v)).term])
        push = Packed(_seq_terms(_eval(te, dsl.Push(s, x)), n + 1))
        assert te.side_condition().eq(z3.BoolVal(True)) or z3.is_true(z3.simplify(te.side_condition()))
        for xs in itertools.product(vals, repeat=n):
            sub = [(a, z3.BitVecVal(c, bits)) for a, c in zip(X, xs)]
            r = base.eval(sub)
            total, srt, soff = r[0], r[1], r[2]
            k = 3
            st = r[k:k + 1 + n]; k += 1 + n
            ioff = r[k]; k += 1
            it = r[k:k + 1 + n]; k += 1 + n
            rv = r[k:k + 1 + n]
            assert ioff == 0
            toks = [str(soff), *_hex128(total), str(srt), str(soff), *_seq_tokens(st, bits, signed),
                    *_seq_tokens(it, bits, signed), *_seq_tokens(rv, bits, signed)]
            for c in vals:
                toks.append(str(cnt.eval(sub + [(V, z3.BitVecVal(c, bits))])[0]))
            for c in vals:
                toks += _seq_tokens(push.eval(sub + [(Xp, z3.BitVecVal(c, bits))]), bits, signed)
            out.append((list(xs), toks))
    return out


def _hex128(v):
    v &= (1 << 128) - 1
    return [format(v >> 64, "x"), format(v & ((1 << 64) - 1), "x")]


def binary_expected(tname, bits, signed):
    """For each value set: [(xs, ys, [seq_eq, set_eq, mset_eq, sorted_eq])] over all pairs."""
    s, t = dsl.Var("s"), dsl.Var("t")
    N = BINARY_MAX + 2
    forms = {}
    for n1 in range(BINARY_MAX + 1):
        for n2 in range(BINARY_MAX + 1):
            X = [z3.BitVec(f"x{i}", bits) for i in range(n1)]
            Y = [z3.BitVec(f"y{i}", bits) for i in range(n2)]
            te = TermEval(SimpleNamespace(args={"s": _mkseq(X, bits, signed, 3), "t": _mkseq(Y, bits, signed, 11)},
                                          regions={}, mem={}), N)
            forms[n1, n2] = (X, Y, Packed([_eval(te, dsl.Cmp("==", s, t)),
                                           _eval(te, dsl.Cmp("==", dsl.SetOf(s), dsl.SetOf(t))),
                                           _eval(te, dsl.Cmp("==", dsl.SortedOf(s), dsl.SortedOf(t))),
                                           _eval(te, dsl.Cmp("==", dsl.SortedOf(s), t))]))
    out = []
    for vals in binary_value_sets(bits, signed):
        L = seqs(vals, BINARY_MAX)
        rows = []
        for xs in L:
            for ys in L:
                X, Y, f = forms[len(xs), len(ys)]
                sub = [(a, z3.BitVecVal(c, bits)) for a, c in zip(X + Y, xs + ys)]
                rows.append((xs, ys, f.eval(sub)))
        out.append((vals, L, rows))
    return out


# ----------------------------------------------------------------------------- gcc program


def _clit(v, bits, signed):
    if signed and v == -2 ** (bits - 1):
        return f"(-INT{bits}_C({2 ** (bits - 1) - 1})-1)"
    return f"INT{bits}_C({v})" if signed else f"UINT{bits}_C({v})"


def _ctable(name, ct, rows, width, bits, signed):
    body = ",\n  ".join("{" + ", ".join(_clit(v, bits, signed) for v in (r + [0] * (width - len(r)))[:width] or [0])
                         + "}" for r in rows)
    return f"static const {ct} {name}[{len(rows)}][{max(width, 1)}] = {{\n  {body}\n}};\n" + \
        f"static const size_t {name}_n[{len(rows)}] = {{{', '.join(str(len(r)) for r in rows)}}};\n"


C_RUN = r"""
@PRDEF
static @CT *dup_@T(const @CT *src, size_t n, size_t extra)
{
  @CT *p;
  if (n + extra == 0)
    return NULL;
  p = malloc((n + extra) * sizeof *p);
  if (n)
    memcpy(p, src, n * sizeof *p);
  return p;
}
static void run_@T(void)
{
  size_t c, i, j, k, w, NU = sizeof U_@T##_n / sizeof U_@T##_n[0];
  for (c = 0; c < NU; c++) {
    size_t n = U_@T##_n[c];
    @CT *p = dup_@T(U_@T[c], n, 0), *d = malloc((n + 1) * sizeof(@CT)), *e;
    struct seq_@T sv = sa_seq_@T(p, n), st, in, r;
    __int128 s;
    size_t rl;
    printf("U @T %zu", c);
    printf(" %zu", sa_lz_@T(p, n));
    s = sa_sum_@T(p, n);
    printf(" %llx %llx", (unsigned long long)((unsigned __int128)s >> 64), (unsigned long long)s);
    printf(" %d", (int)sa_sorted_@T(p, n));
    st = sa_strip_@T(p, n);
    printf(" %zu %zu", n ? (size_t)(st.p - p) : (size_t)0, st.len);
    for (k = 0; k < st.len; k++) PR_@T(st.p[k]);
    in = sa_init_@T(p, n);
    if (in.p != p) printf(" INIT_VIEW_MOVED");
    printf(" %zu", in.len);
    for (k = 0; k < in.len; k++) PR_@T(in.p[k]);
    rl = sa_reverse_@T(p, n, d);
    printf(" %zu", rl);
    for (k = 0; k < rl; k++) PR_@T(d[k]);
    r = sa_reverse_seq_@T(sv, d);
    if (r.p != d || r.len != rl) printf(" REVERSE_SEQ_DIFFERS");
    for (w = 0; w < sizeof V_@T / sizeof V_@T[0]; w++) {
      printf(" %zu", sa_count_@T(p, n, V_@T[w]));
      if (sa_count_seq_@T(sv, V_@T[w]) != sa_count_@T(p, n, V_@T[w])) printf(" COUNT_SEQ_DIFFERS");
    }
    for (w = 0; w < sizeof V_@T / sizeof V_@T[0]; w++) {
      size_t pl = sa_push_@T(p, n, V_@T[w], d);
      printf(" %zu", pl);
      for (k = 0; k < pl; k++) PR_@T(d[k]);
      e = dup_@T(p, n, 1);                     /* in place: dst == src */
      if (sa_push_@T(e, n, V_@T[w], e) != pl || memcmp(e, d, pl * sizeof *d)) printf(" PUSH_IN_PLACE_DIFFERS");
      r = sa_push_seq_@T(sv, V_@T[w], e);
      if (r.p != e || r.len != pl || memcmp(e, d, pl * sizeof *d)) printf(" PUSH_SEQ_DIFFERS");
      free(e);
    }
    if (sa_lz_seq_@T(sv) != sa_lz_@T(p, n) || sa_sum_seq_@T(sv) != s || sa_sorted_seq_@T(sv) != sa_sorted_@T(p, n)
        || sa_strip_seq_@T(sv).p != st.p || sa_strip_seq_@T(sv).len != st.len
        || sa_init_seq_@T(sv).p != in.p || sa_init_seq_@T(sv).len != in.len)
      printf(" SEQ_VARIANT_DIFFERS");
    printf("\n");
    free(p); free(d);
  }
  for (w = 0; w < 2; w++) {
    const @CT (*L)[@BW] = w ? B1_@T : B0_@T;
    const size_t *Ln = w ? B1_@T##_n : B0_@T##_n;
    size_t NB = w ? sizeof B1_@T##_n / sizeof(size_t) : sizeof B0_@T##_n / sizeof(size_t);
    for (i = 0; i < NB; i++) for (j = 0; j < NB; j++) {
      size_t n1 = Ln[i], n2 = Ln[j];
      @CT *a = dup_@T(L[i], n1, 0), *b = dup_@T(L[j], n2, 0);
      struct seq_@T sa = sa_seq_@T(a, n1), sb = sa_seq_@T(b, n2);
      bool r0 = sa_seq_eq_@T(a, n1, b, n2), r1 = sa_set_eq_@T(a, n1, b, n2),
           r2 = sa_mset_eq_@T(a, n1, b, n2), r3 = sa_sorted_eq_@T(a, n1, b, n2);
      printf("B @T %zu %zu %zu %d %d %d %d", w, i, j, (int)r0, (int)r1, (int)r2, (int)r3);
      if (sa_seq_eq_seq_@T(sa, sb) != r0 || sa_set_eq_seq_@T(sa, sb) != r1 || sa_mset_eq_seq_@T(sa, sb) != r2
          || sa_sorted_eq_seq_@T(sa, sb) != r3) printf(" SEQ_VARIANT_DIFFERS");
      printf("\n");
      free(a); free(b);
    }
  }
}
"""


def c_program(cases):
    """cases: {tname: (unary_rows, binary_sets)} -> C source printing U / B lines."""
    src = ["#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n#include \"spec_helpers.h\"\n"]
    for tname, bits, signed in TYPES:
        if tname not in cases:
            continue
        ct = CTYPE[tname]
        unary, binary = cases[tname]
        src.append(_ctable(f"U_{tname}", ct, [xs for xs, _ in unary], UNARY_MAX, bits, signed))
        vals = unary_values(bits, signed)
        src.append(f"static const {ct} V_{tname}[] = {{{', '.join(_clit(v, bits, signed) for v in vals)}}};\n")
        for w, (_, L, _) in enumerate(binary):
            src.append(_ctable(f"B{w}_{tname}", ct, L, BINARY_MAX, bits, signed))
        src.append(C_RUN.replace("@T##", tname).replace("@T", tname).replace("@CT", ct)
                   .replace("@PRDEF", f'#define PR_{tname}(x) printf(" %lld", (long long)(x))' if signed
                            else f'#define PR_{tname}(x) printf(" %llu", (unsigned long long)(x))').replace("@BW", str(BINARY_MAX)))
    src.append("int main(void)\n{\n" + "".join(f"  run_{t}();\n" for t, _, _ in TYPES if t in cases)
               + "  return 0;\n}\n")
    return "".join(src)


def expected_lines(cases):
    out = []
    for tname, bits, signed in TYPES:
        if tname not in cases:
            continue
        unary, binary = cases[tname]
        out += [f"U {tname} {c} " + " ".join(toks) for c, (_, toks) in enumerate(unary)]
        for w, (_, L, rows) in enumerate(binary):
            nb = len(L)
            out += [f"B {tname} {w} {k // nb} {k % nb} " + " ".join(map(str, r)) for k, (_, _, r) in enumerate(rows)]
    return out


def _need(tool):
    if shutil.which(tool) is None:
        pytest.skip(f"{tool} not installed")


@pytest.mark.parametrize("tname", [t for t, _, _ in TYPES])
def test_helpers_agree_with_z3_semantics(tname, tmp_path):
    """gcc-compiled helpers == DSL semantics on the exhaustive grid (one element type)."""
    _need("gcc")
    bits, signed = next((b, s) for t, b, s in TYPES if t == tname)
    cases = {tname: (unary_expected(tname, bits, signed), binary_expected(tname, bits, signed))}
    c = tmp_path / "diff.c"
    c.write_text(c_program(cases))
    exe = tmp_path / "diff"
    cc = subprocess.run(["gcc", "-std=gnu99", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                         "-fno-sanitize-recover=all", "-I", str(HEADER_DIR), str(c), "-o", str(exe)],
                        capture_output=True, text=True)
    assert cc.returncode == 0, cc.stderr[-3000:]
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr[-3000:]
    got, want = run.stdout.splitlines(), expected_lines(cases)
    assert len(got) == len(want)
    bad = [(w, g) for w, g in zip(want, got) if w != g]
    assert not bad, "first mismatches (want, got):\n" + "\n".join(f"{w}\n{g}" for w, g in bad[:5])


def test_grid_covers_edge_cases():
    """The grid contains the cases the rules single out: empty sequences, all-zero sequences
    (Strip = empty), sums that need more than 64 bits, and min / max / -1 elements."""
    unary = unary_expected("u64", 64, False)
    assert any(xs == [] for xs, _ in unary)
    allzero = [toks for xs, toks in unary if xs and all(x == 0 for x in xs)]
    assert allzero and all(t[5] == "0" for t in allzero)          # Strip length 0
    big = [toks for xs, toks in unary if xs == [2 ** 64 - 1] * 4]
    assert big[0][1] == "3"                                       # 4·(2^64-1) needs the high word
    neg = [toks for xs, toks in unary_expected("i8", 8, True) if xs == [-128, -1]]
    assert neg[0][1:3] == ["ffffffffffffffff", format((1 << 64) - 129, "x")]   # Sum = -129


def test_header_compiles_strict_and_twice(tmp_path):
    """C99 (+ __int128) with -pedantic-errors except for __int128, included twice, and with a
    harness that defines its own `struct seq_u8` first."""
    _need("gcc")
    c = tmp_path / "inc.c"
    c.write_text("struct seq_u8 { const unsigned char *p; unsigned long len; };\n#define SA_SEQ_u8_DEFINED\n"
                 "#include \"spec_helpers.h\"\n#include \"spec_helpers.h\"\n"
                 "int main(void) { uint8_t a[2] = {0, 3}; struct seq_u8 s = sa_strip_u8(a, 2);\n"
                 "  return !(s.len == 1 && s.p == a + 1 && sa_sum_i64(0, 0) == 0); }\n")
    exe = tmp_path / "inc"
    r = subprocess.run(["gcc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-Wno-pedantic", "-I", str(HEADER_DIR),
                        str(c), "-o", str(exe)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert subprocess.run([str(exe)]).returncode == 0


# ----------------------------------------------------------------------------- CBMC proofs

C_REF = r"""
#include <stdlib.h>
#include "spec_helpers.h"
#define B @B
@CT nondet_elem(void);
size_t nondet_size(void);
static @CT *xmalloc(size_t k)            /* exact-size heap buffer (allocation does not fail) */
{ @CT *p = malloc(k * sizeof(@CT)); __CPROVER_assume(p != NULL); return p; }
static @CT *mk(size_t *n, size_t extra)
{ size_t k = nondet_size(); __CPROVER_assume(k <= B); *n = k; return xmalloc(k + extra); }
/* naive specifications: the structural definitions of semadapt/spec.py */
static size_t ref_lz(const @CT *p, size_t n) { return (n == 0 || p[0] != 0) ? 0 : 1 + ref_lz(p + 1, n - 1); }
/* Sum by its snoc form (lemma sum_snoc of spec.py, proved by induction there): Sum(s[0..n)) =
   Sum(s[0..n-1)) + ext(s[n-1]); the left-recursive form makes the SAT problem easy (a right fold
   against the helper's left fold needs associativity of 128-bit addition, which CBMC proves
   only after minutes). */
static __int128 ref_sum(const @CT *p, size_t n) { return n == 0 ? 0 : ref_sum(p, n - 1) + (__int128)p[n - 1]; }
static size_t ref_count(const @CT *p, size_t n, @CT v)
{ return n == 0 ? 0 : (size_t)(p[0] == v) + ref_count(p + 1, n - 1, v); }
static bool ref_seq_eq(const @CT *a, size_t na, const @CT *b, size_t nb)
{ return na == nb && (na == 0 || (a[0] == b[0] && ref_seq_eq(a + 1, na - 1, b + 1, nb - 1))); }
static bool ref_pairwise_sorted(const @CT *p, size_t n)
{ size_t i, j; for (i = 0; i < n; i++) for (j = i + 1; j < n; j++) if (!(p[i] <= p[j])) return false; return true; }
static bool ref_occurs(const @CT *p, size_t n, @CT v) { return ref_count(p, n, v) > 0; }
static bool ref_set_eq(const @CT *a, size_t na, const @CT *b, size_t nb)
{ size_t i; for (i = 0; i < na; i++) if (!ref_occurs(b, nb, a[i])) return false;
  for (i = 0; i < nb; i++) if (!ref_occurs(a, na, b[i])) return false; return true; }
int main(void)
{
@BODY
  return 0;
}
"""

CBMC_BODY = {
    "lz": "size_t n; @CT *a = mk(&n, 0); __CPROVER_assert(sa_lz_@T(a, n) == ref_lz(a, n), \"lz\");",
    "sum": "size_t n; @CT *a = mk(&n, 0); __int128 s = sa_sum_@T(a, n);\n"
           "__CPROVER_assert(s == ref_sum(a, n), \"sum\");\n"
           "/* lemma sum_bounds: lo*n <= Sum <= hi*n, products as shifts as in spec.py (hi = 2^SH - 1) */\n"
           "__CPROVER_assert(@LON <= s && s <= ((__int128)n << @SH) - (__int128)n, \"sum_bounds\");",
    "count": "size_t n; @CT *a = mk(&n, 0); @CT v = nondet_elem();\n"
             "__CPROVER_assert(sa_count_@T(a, n, v) == ref_count(a, n, v), \"count\");",
    "seq_eq": "size_t na, nb; @CT *a = mk(&na, 0), *b = mk(&nb, 0); size_t k = nondet_size(); bool r = sa_seq_eq_@T(a, na, b, nb);\n"
              "__CPROVER_assert(r == ref_seq_eq(a, na, b, nb), \"seq_eq\");\n"
              "if (r && k < na) __CPROVER_assert(a[k] == b[k], \"seq_eq pointwise\");",
    "set_eq": "size_t na, nb; @CT *a = mk(&na, 0), *b = mk(&nb, 0); @CT v = nondet_elem(); bool r = sa_set_eq_@T(a, na, b, nb);\n"
              "__CPROVER_assert(r == ref_set_eq(a, na, b, nb), \"set_eq\");\n"
              "if (r) __CPROVER_assert(ref_occurs(a, na, v) == ref_occurs(b, nb, v), \"set_eq: same members\");",
    "mset_eq": "size_t na, nb, i, j; @CT *a = mk(&na, 0), *b = mk(&nb, 0); @CT v = nondet_elem();\n"
               "/* sound: only for permutations (equal lengths, equal count of every value v) */\n"
               "if (sa_mset_eq_@T(a, na, b, nb))\n"
               "  __CPROVER_assert(na == nb && ref_count(a, na, v) == ref_count(b, nb, v), \"mset_eq => permutation\");\n"
               "/* complete: every permutation c of a is accepted */\n"
               "@CT *c = xmalloc(na); size_t pi[B];\n"
               "for (i = 0; i < na; i++) { pi[i] = nondet_size(); __CPROVER_assume(pi[i] < na);\n"
               "  for (j = 0; j < i; j++) __CPROVER_assume(pi[j] != pi[i]); c[i] = a[pi[i]]; }\n"
               "__CPROVER_assert(sa_mset_eq_@T(a, na, c, na), \"permutation => mset_eq\");",
    "sorted": "size_t n; @CT *a = mk(&n, 0); __CPROVER_assert(sa_sorted_@T(a, n) == ref_pairwise_sorted(a, n), \"sorted\");",
    "sorted_eq": "size_t na, nb, i, j; @CT *a = mk(&na, 0), *b = mk(&nb, 0); @CT v = nondet_elem();\n"
                 "/* sound: b is an ascending permutation of a */\n"
                 "if (sa_sorted_eq_@T(a, na, b, nb))\n"
                 "  __CPROVER_assert(na == nb && ref_count(a, na, v) == ref_count(b, nb, v) && ref_pairwise_sorted(b, nb),\n"
                 "                   \"Sorted(a) == b => b ascending permutation of a\");\n"
                 "/* complete: the ascending permutation c of a is accepted */\n"
                 "@CT *c = xmalloc(na); size_t pi[B];\n"
                 "for (i = 0; i < na; i++) { pi[i] = nondet_size(); __CPROVER_assume(pi[i] < na);\n"
                 "  for (j = 0; j < i; j++) __CPROVER_assume(pi[j] != pi[i]); c[i] = a[pi[i]]; }\n"
                 "__CPROVER_assume(ref_pairwise_sorted(c, na));\n"
                 "__CPROVER_assert(sa_sorted_eq_@T(a, na, c, na), \"ascending permutation => Sorted(a) == c\");",
    "strip": "size_t n; @CT *a = mk(&n, 0); size_t k = nondet_size(); struct seq_@T s = sa_strip_@T(a, n);\n"
             "__CPROVER_assert(s.len <= n && s.p == a + (n - s.len), \"strip: suffix view\");\n"
             "__CPROVER_assert(n - s.len == ref_lz(a, n), \"strip: drops LZ elements\");\n"
             "if (k < n - s.len) __CPROVER_assert(a[k] == 0, \"strip: dropped zeros\");\n"
             "if (s.len > 0) __CPROVER_assert(s.p[0] != 0, \"strip: starts nonzero\");",
    "init": "size_t n; @CT *a = mk(&n, 0); struct seq_@T s = sa_init_@T(a, n);\n"
            "__CPROVER_assert(s.p == a && s.len == (n == 0 ? 0 : n - 1), \"init\");",
    "reverse": "size_t n, m; @CT *a = mk(&n, 0); @CT *d = xmalloc(n); size_t k = nondet_size();\n"
               "@CT a0 = n ? a[0] : 0;\n"
               "m = sa_reverse_@T(a, n, d);\n"
               "__CPROVER_assert(m == n, \"reverse: length\");\n"
               "if (k < n) __CPROVER_assert(d[k] == a[n - 1 - k], \"reverse: elements\");\n"
               "if (n) __CPROVER_assert(a[0] == a0, \"reverse: source unchanged\");",
    "push": "size_t n, m; @CT *a = mk(&n, 1); @CT *d = xmalloc(n + 1); @CT x = nondet_elem();\n"
            "size_t k = nondet_size(); __CPROVER_assume(k <= n);\n"
            "@CT ak = k < n ? a[k] : 0;\n"
            "m = sa_push_@T(a, n, x, d);\n"
            "__CPROVER_assert(m == n + 1, \"push: length\");\n"
            "__CPROVER_assert(d[k] == (k < n ? a[k] : x), \"push: elements\");\n"
            "m = sa_push_@T(a, n, x, a);\n"
            "__CPROVER_assert(m == n + 1 && a[k] == (k < n ? ak : x), \"push in place\");",
}

CBMC_FLAGS = ["--bounds-check", "--pointer-check", "--signed-overflow-check", "--unwinding-assertions"]


def cbmc_harness(helper, tname, bound=CBMC_BOUND):
    bits, signed = next((b, s) for t, b, s in TYPES if t == tname)
    body = CBMC_BODY[helper].replace("@LON", f"-((__int128)n << {bits - 1})" if signed else "0") \
        .replace("@SH", str(bits - 1 if signed else bits))
    src = C_REF.replace("@BODY", "  " + body.replace("\n", "\n  ")).replace("@B", str(bound))
    return src.replace("@CT", CTYPE[tname]).replace("@T", tname)


def run_cbmc(helper, tname, bound=None, timeout=900):
    """(ok, seconds, tail of the output) for one CBMC proof."""
    bound = CBMC_BOUND_OF.get(helper, CBMC_BOUND) if bound is None else bound
    forced = os.environ.get("SA_CBMC_SOLVER")       # e.g. "cadical", "minisat2" (measurements)
    solver = ["--sat-solver", forced] if forced else ["--sat-solver", "cadical"] if helper in CADICAL else []
    with tempfile.TemporaryDirectory() as d:
        c = Path(d) / f"{helper}_{tname}.c"
        c.write_text(cbmc_harness(helper, tname, bound))
        t0 = time.time()
        r = subprocess.run(["cbmc", str(c), "-I", str(HEADER_DIR), "--unwind", str(bound + 2), *CBMC_FLAGS, *solver],
                           capture_output=True, text=True, timeout=timeout)
        dt = time.time() - t0
    out = r.stdout + r.stderr
    return r.returncode == 0 and "VERIFICATION SUCCESSFUL" in out, dt, out[-2500:]


_PROOFS: dict = {}


def _all_proofs(bound=None):
    if bound is not None or not _PROOFS:
        out = {} if bound is not None else _PROOFS
        jobs = [(h, t) for h in HELPERS for t, _, _ in TYPES]
        workers = int(os.environ.get("SA_CBMC_JOBS", 0)) or min(len(jobs), max(1, (os.cpu_count() or 4) // 2))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for job, res in zip(jobs, ex.map(lambda j: run_cbmc(*j, bound=bound, timeout=3600), jobs)):
                out[job] = res
        return out
    return _PROOFS


@pytest.mark.parametrize("helper", HELPERS)
def test_cbmc_proves_helper_matches_naive_spec(helper):
    """CBMC: helper == naive specification for all inputs of length <= 6 (5 for mset_eq and
    sorted_eq), every element type."""
    _need("cbmc")
    proofs = _all_proofs()
    for t, _, _ in TYPES:
        ok, dt, out = proofs[helper, t]
        assert ok, f"{helper}/{t} ({dt:.1f}s):\n{out}"


def test_cbmc_finds_a_wrong_helper(tmp_path):
    """Sanity: the harnesses can fail. A Sum that drops sign extension (i8) is refuted."""
    _need("cbmc")
    c = tmp_path / "bad.c"
    c.write_text(cbmc_harness("sum", "i8").replace("sa_sum_i8(a, n)", "bad_sum(a, n)").replace(
        "int main(void)", "static __int128 bad_sum(const int8_t *p, size_t n)\n"
        "{ __int128 s = 0; size_t i; for (i = 0; i < n; i++) s += (uint8_t)p[i]; return s; }\nint main(void)"))
    r = subprocess.run(["cbmc", str(c), "-I", str(HEADER_DIR), "--unwind", "8", *CBMC_FLAGS],
                       capture_output=True, text=True, timeout=300)
    assert "VERIFICATION FAILED" in r.stdout


if __name__ == "__main__" and "--measure" in sys.argv:
    t0 = time.time()
    bound = int(sys.argv[sys.argv.index("--bound") + 1]) if "--bound" in sys.argv else None
    res = _all_proofs(bound)
    print(f"bound {bound or 'default'}: wall {time.time() - t0:.1f}s, SA_CBMC_JOBS={os.environ.get('SA_CBMC_JOBS', 'cpus/2')}")
    print("| helper | " + " | ".join(t for t, _, _ in TYPES) + " |")
    print("|---|" + "---|" * len(TYPES))
    for h in HELPERS:
        print(f"| {h} | " + " | ".join(("" if res[h, t][0] else "FAIL ") + f"{res[h, t][1]:.1f}"
                                         for t, _, _ in TYPES) + " |")

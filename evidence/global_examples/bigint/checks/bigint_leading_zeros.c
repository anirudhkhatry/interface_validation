/* bigint: edge from_str -> is_64_bit.  Real CRUST-bench C, unchanged.
 *
 * Plan under test (BAD):  beta_from_str  = digits with leading zeros stripped   (a "natural" Rust choice)
 *                          alpha_is_64_bit = digits as they are
 * Check C (adapter existence): two C inputs whose Rust values are EQUAL but which
 * is_64_bit must answer differently  =>  no adapter can exist on this edge.
 *
 *   cbmc bigint_leading_zeros.c --unwind 12 --no-malloc-may-fail --refine -DDIGMAX="'1'" --trace  -> FAILURE (witness)
 *   cbmc bigint_leading_zeros.c --unwind 12 --no-malloc-may-fail --refine -DKEEP_ZEROS               -> SUCCESS (good plan)
 */
#include "../c_src/bigint.h"   /* verbatim copy of CRUST-bench CBench/bigint/src/bigint.h */
#define MAXD 10
#ifndef DIGMAX
#define DIGMAX '9'
#endif
char nondet_char(void); unsigned nondet_len(void);

static void arbitrary_digits(char *s) {
  unsigned len = nondet_len(); __CPROVER_assume(len >= 1 && len <= MAXD);
  for (unsigned i = 0; i < len; i++) { s[i] = nondet_char(); __CPROVER_assume(s[i] >= '0' && s[i] <= DIGMAX); }
  s[len] = 0;
}

/* beta_from_str and Rust-side equality, computed without copying:
 * BAD plan: Rust digits = C digits with leading zeros stripped (as
 * bigint_remove_leading_zeros does: all zeros -> [0]).  GOOD plan: C digits as-is. */
static size_t first_kept(bigint v) {
#ifndef KEEP_ZEROS
  size_t k = 0; while (k + 1 < v.size && v.digits[k] == 0) k++; return k;   /* BAD: strip */
#else
  return 0;                                                                  /* GOOD: keep */
#endif
}
static int same_rust_value(bigint a, bigint b) {
  size_t ka = first_kept(a), kb = first_kept(b);
  if (a.size - ka != b.size - kb || a.is_negative != b.is_negative) return 0;
  for (size_t i = 0; i < a.size - ka; i++) if (a.digits[ka + i] != b.digits[kb + i]) return 0;
  return 1;
}

int main(void) {
  char s1[MAXD + 1], s2[MAXD + 1];
  arbitrary_digits(s1); arbitrary_digits(s2);
  bigint v1 = bigint_from_string(s1), v2 = bigint_from_string(s2);
  __CPROVER_assume(same_rust_value(v1, v2));  /* Rust cannot tell them apart */
  __CPROVER_assert(bigint_is_64_bit(v1) == bigint_is_64_bit(v2),
                   "C: is_64_bit agrees whenever the Rust values agree (an adapter can exist)");
  return 0;
}

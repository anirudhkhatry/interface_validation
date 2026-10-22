/* bigint: FAN-IN. Two producers, one consumer: from_str -> add  and  from_int -> add.
 * Real CRUST-bench C, unchanged.
 *
 * Plan under test (BAD):  beta_from_str = MSB-first (as C),  beta_from_int = LSB-first
 *                         (the natural order of a `n % 10` loop),  alpha_add = MSB-first.
 * Per edge, check C passes for BOTH edges (from_str->add: identity; from_int->add: reverse).
 * Fan-in coherence asks: can ONE add serve both producers?  A Rust BigInt does not record
 * which function made it, so equal Rust values must mean the same C value:
 *   exists s, n.  beta_from_str(from_string(s)) == beta_from_int(from_int(n))
 *                 and  alpha_add(from_string(s)) != alpha_add(from_int(n))
 *
 *   cbmc bigint_fanin.c --unwind 101 --object-bits 12 --no-malloc-may-fail --trace           -> FAILURE ("42" from from_str vs 24 from from_int)
 *   cbmc bigint_fanin.c --unwind 101 --object-bits 12 --no-malloc-may-fail -DFROM_INT_MSB    -> SUCCESS (good plan)
 */
#include "../c_src/bigint.h"
#define MAXD 2
char nondet_char(void); unsigned nondet_len(void);

int main(void) {
  unsigned len = nondet_len(); __CPROVER_assume(len >= 1 && len <= MAXD);
  char s[MAXD + 1];
  for (unsigned i = 0; i < len; i++) { s[i] = nondet_char(); __CPROVER_assume(s[i] >= '1' && s[i] <= '9'); }
  s[len] = 0;
  bigint a = bigint_from_string(s);
  for (long n = 1; n <= 99; n++) {        /* every n in 1..99, concretely: cheap for the solver */
  bigint b = bigint_from_int(n);

  /* Rust digit vectors according to each producer's output rule */
  unsigned char ra[MAXD], rb[MAXD + 1];
  for (size_t i = 0; i < a.size; i++) ra[i] = a.digits[i];                          /* MSB-first */
  for (size_t i = 0; i < b.size; i++)
#ifdef FROM_INT_MSB
    rb[i] = b.digits[i];                                                            /* GOOD: MSB-first */
#else
    rb[i] = b.digits[b.size - 1 - i];                                               /* BAD: LSB-first */
#endif
  int same_rust = a.size == b.size;
  for (size_t i = 0; same_rust && i < a.size; i++) same_rust = ra[i] == rb[i];
  if (!same_rust) continue;                                        /* add sees the same Rust value */

  int same_c = 1;                                                  /* alpha_add: C digits, MSB-first */
  for (size_t i = 0; i < a.size; i++) same_c = same_c && a.digits[i] == b.digits[i];
  __CPROVER_assert(same_c, "fan-in: equal Rust BigInts mean the same C bigint");
  }
  return 0;
}

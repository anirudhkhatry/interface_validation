/* impcheck: edge clause_init -> clauses_equivalent (via clause_table, a hash table of
 * Box<dyn Any> in RBench).  Real CRUST-bench C (lrat_check.c), unchanged.
 *
 * C: clause_init returns calloc(nb_lits+1) with cls[nb_lits] = 0; every consumer
 *    (clauses_equivalent, check_clause's hint loop, lrat_check_validate_sat) reads to the 0.
 * Rust (RBench): clause_init(..) -> Vec<i32>;  clauses_equivalent(&[i32], &[i32]).
 *
 * Check A5 on the edge: the Rust value the producer's rule returns (after the adapter)
 * must equal the Rust value the consumer's rule expects.
 *
 *   -DPLAN=0  bad plan:   producer drops the 0, consumer reads to the 0 (identity adapter)  -> FAILURE
 *   -DPLAN=1  good:       same rules + adapter c = push(0)                                   -> SUCCESS
 *   -DPLAN=2  bad adapter: c = overwrite last element with 0 (off by one)                    -> FAILURE
 *   -DPLAN=3  good plan:  both sides drop the 0, consumer uses the slice length             -> SUCCESS
 *   -DPLAN=3 -DALLOW_ZERO_LITS   same plan, but literals may be 0 (outside the DIMACS domain) -> FAILURE
 *
 *   cbmc impcheck_terminator.c -DPLAN=n --unwind 6 --unwinding-assertions --no-malloc-may-fail --trace
 */
#include "../c_src/lrat_check.c"   /* verbatim copy of CBench/impcheck/src/trusted/lrat_check.c */
void* trusted_utils_calloc(u64 nb_objs, u64 size_per_obj) { return calloc(nb_objs, size_per_obj); }

#ifndef PLAN
#define PLAN 0
#endif
#define MAXL 3
int nondet_int(void);

int main(void) {
  int n = nondet_int(); __CPROVER_assume(n >= 0 && n <= MAXL);
  int data[MAXL];
  for (int i = 0; i < n; i++) {
    data[i] = nondet_int();
#ifndef ALLOW_ZERO_LITS
    __CPROVER_assume(data[i] != 0);              /* domain D: DIMACS literals are non-zero */
#endif
  }
  int *cls = clause_init(data, n);               /* the real producer */

  /* producer rule beta_clause_init, then the adapter on the edge */
  int got[MAXL + 1]; int got_len;
#if PLAN == 3
  got_len = n; for (int i = 0; i < n; i++) got[i] = cls[i];                      /* drop the 0 */
#else
  got_len = n; for (int i = 0; i < n; i++) got[i] = cls[i];                      /* drop the 0 */
#  if PLAN == 1
  got[got_len++] = 0;                                                           /* adapter: push(0) */
#  elif PLAN == 2
  if (got_len > 0) got[got_len - 1] = 0;                                        /* adapter: off by one */
#  endif
#endif

  /* consumer rule alpha_clauses_equivalent: which Rust slice represents C's int* */
  int first0 = 0; while (cls[first0] != 0) first0++;                           /* how far C reads */
  int want[MAXL + 1]; int want_len;
#if PLAN == 3
  want_len = first0;     for (int i = 0; i < want_len; i++) want[i] = cls[i];  /* the literals only */
#else
  want_len = first0 + 1; for (int i = 0; i < want_len; i++) want[i] = cls[i];  /* literals and the 0 */
#endif

  __CPROVER_assert(got_len == want_len, "A5: same slice length");
  for (int i = 0; i < want_len && i < got_len; i++) __CPROVER_assert(got[i] == want[i], "A5: same elements");
  return 0;
}

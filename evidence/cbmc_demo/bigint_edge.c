#include "/nas/CRUST-bench-COLM/CRUST-bench/datasets/CBench/bigint/src/bigint.h"   /* the real C, unchanged */
#define MAXD 3                                     /* bound: up to 3 digits */

char nondet_char(void); unsigned nondet_len(void);
int main(void) {
  /* an arbitrary valid C input to the producer: a decimal string of 1..MAXD digits */
  unsigned len = nondet_len(); __CPROVER_assume(len >= 1 && len <= MAXD);
  char s[MAXD + 1];
  for (unsigned i = 0; i < len; i++) { s[i] = nondet_char(); __CPROVER_assume(s[i] >= '0' && s[i] <= '9'); }
  s[len] = 0;
  bigint v = bigint_from_string(s);                /* producer runs symbolically, including malloc */

  /* plan rules on the edge  from_str -> add  (Rust Vec<u8> modelled as array + length) */
  unsigned char out[MAXD], in[MAXD];
  for (size_t i = 0; i < v.size; i++) out[i] = (unsigned char)v.digits[i];               /* beta_from_str: MSB first */
  for (size_t i = 0; i < v.size; i++) in[i]  = (unsigned char)v.digits[v.size - 1 - i];  /* alpha_add:   LSB first */

#ifdef ADAPTER_REVERSE
  unsigned char c[MAXD];
  for (size_t i = 0; i < v.size; i++) c[i] = out[v.size - 1 - i];                       /* candidate adapter c */
  for (size_t i = 0; i < v.size; i++) __CPROVER_assert(c[i] == in[i], "adapter c(beta) == alpha");
#else
  for (size_t i = 0; i < v.size; i++) __CPROVER_assert(out[i] == in[i], "A5: pass through unchanged");
#endif
  return 0;
}

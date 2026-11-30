/* Verbatim excerpt of c/gfc.c: the Speck block-cipher helpers (macros, speck_expand,
 * speck_encrypt). Excluded: F, fe, fe_inv, gfc_encrypt, gfc_decrypt (struct GFC holds the
 * run-time pointer `uint32_t* speck_exp`; F also type-puns uint64_t through uint32_t*),
 * gfc_init (double, sqrt/ceil, calloc), gfc_destroy (free). Only //@ requires are added. */
#define SPECK_TYPE uint32_t
#define SPECK_ROUNDS 27
#define SPECK_KEY_LEN 4

#define ROR(x, r) ((x >> r) | (x << ((sizeof(SPECK_TYPE) * 8) - r)))
#define ROL(x, r) ((x << r) | (x >> ((sizeof(SPECK_TYPE) * 8) - r)))
#define R(x, y, k) (x = ROR(x, 8), x += y, x ^= k, y = ROL(y, 3), y ^= x)

//@ requires valid(K, 4) && valid(S, 27)
void speck_expand(SPECK_TYPE const K[SPECK_KEY_LEN],
                  SPECK_TYPE S[SPECK_ROUNDS]) {
  SPECK_TYPE i, b = K[0];
  SPECK_TYPE a[SPECK_KEY_LEN - 1];

  for (i = 0; i < (SPECK_KEY_LEN - 1); i++) {
    a[i] = K[i + 1];
  }
  S[0] = b;
  for (i = 0; i < SPECK_ROUNDS - 1; i++) {
    R(a[i % (SPECK_KEY_LEN - 1)], b, i);
    S[i + 1] = b;
  }
}

//@ requires valid(pt, 2) && valid(ct, 2) && valid(K, 27)
void speck_encrypt(SPECK_TYPE const pt[2], SPECK_TYPE ct[2],
                   SPECK_TYPE const K[SPECK_ROUNDS]) {
  SPECK_TYPE i;
  ct[0] = pt[0];
  ct[1] = pt[1];

  for (i = 0; i < SPECK_ROUNDS; i++) {
    R(ct[1], ct[0], K[i]);
  }
}

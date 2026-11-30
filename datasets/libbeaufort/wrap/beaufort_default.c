/* CBMC harness unit for libbeaufort (not part of the library).
 *
 * 1. The CBMC harness compiles all sources as one translation unit, and each of tableau.c,
 *    encrypt.c, decrypt.c defines its own `static size_t ssize(const char *)`: "function body
 *    'ssize' defined twice". The three files are included here verbatim, each with `ssize`
 *    renamed by a macro (their code is unchanged).
 * 2. The prescribed Rust interface takes `mat: &[&[u8]]`, which neither the contract language
 *    (no slice of slices) nor the CBMC harness generator (no `char **` inputs) can express. The
 *    wrappers fix `mat = NULL`, i.e. the library's default tableau built from BEAUFORT_ALPHA. */
#include <beaufort.h>

#define ssize ssize_tableau
#include "../c/tableau.c"
#undef ssize
#define ssize ssize_encrypt
#include "../c/encrypt.c"
#undef ssize
#define ssize ssize_decrypt
#include "../c/decrypt.c"
#undef ssize

char *beaufort_encrypt_default(const char *src, const char *key) {
  return beaufort_encrypt(src, key, 0);
}

char *beaufort_decrypt_default(const char *src, const char *key) {
  return beaufort_decrypt(src, key, 0);
}

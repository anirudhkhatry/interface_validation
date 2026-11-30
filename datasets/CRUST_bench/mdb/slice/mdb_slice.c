/* Verbatim slice of c/mdb.c (CBMC back end, wave 3): mdb_status and mdb_hash with the declarations they use.
 * Why a slice: c/mdb.c has the mutable global 'static char pathbuf[4096]' (written by mdb_open / mdb_create
 * only), and the CBMC back end treats every two-run refutation (B, C, D) in a program with mutable globals as
 * inconclusive, whether or not the function reaches the global. Bodies below are copied unchanged. */
#include "../c/mdb.h"

static mdb_status_t mdb_status(uint8_t code, const char *desc) {
  mdb_status_t s;
  s.code = code;
  s.desc = desc;
  return s;
}

static uint32_t mdb_hash(const char *key) {
  uint32_t ret = 0;
  for (uint32_t i = 0; *key != '\0'; ++key, ++i) {
    ret += (uint32_t)*key * i;
  }
  return ret;
}

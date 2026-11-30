/* Verbatim excerpt of c/ltre.c: the bitset helpers used for symbol sets (symset_t, 32 bytes)
 * and for NFA-state sets during the powerset construction. Excluded: everything else (see
 * NOTES.md): linked NFA/DFA state graphs (struct nstate / dstate with self-referential
 * pointers and a flexible array member), char ** cursors (parse_*, leb128_*), strings
 * (symset_fmt, ltre_decompile, ltre_fixed_string), malloc'd graphs (ltre_compile, ...). */
#include <stdbool.h>
#include <stdint.h>

// do not switch out these `unsigned`s for `int`s without a benchmark. on
// x86_64, `unsigned` saves us a `cdqe` instruction in the fragment `id / 8`
// and speeds up the hot loop in `dfa_step` by 10%
static bool bitset_get(uint8_t bitset[], unsigned id) {
  return bitset[id / 8] & 1 << id % 8;
}

static void bitset_set(uint8_t bitset[], unsigned id) {
  bitset[id / 8] |= 1 << id % 8;
}

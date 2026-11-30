/* Verbatim excerpt of c/bitset.h (macros, bitset_t) and c/bitset.c (the query and update
 * functions). Excluded: cb_bitset_new / cb_bitset_delete (allocation; Rust `new` / `delete(self)`),
 * cb_bitset_to_string (returns a NUL-terminated char*; Rust `String`), cb_bitset_write /
 * cb_bitset_read (file I/O, path strings). No annotations are added; the contracts state that the struct
 * is valid, `flip` holds a C bool (0/1), the byte array holds __bitset_size(size) bytes (the
 * slice's bound: size <= 24, i.e. at most 3 bytes) and indices are in range. */
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

// Returns the number of bytes needed to store a number of bits
#define __bitset_size(nbits) ((nbits + 7) >> 3)

// Returns the index of the bit in bitset->array (=idx/8)
#define __bitset_byte(idx) ((idx) >> 3)

// Returns the bit mask
#define __bitset_bit_mask(idx) (1 << ((idx)&0x7))

typedef struct bitset_t {
  bool flip;
  size_t size;
  size_t count;
  uint8_t *array;
} bitset_t;

size_t cb_bitset_count(bitset_t *bs) {
  return (bs->flip ? (bs->size - bs->count) : bs->count);
}

size_t cb_bitset_size(bitset_t *bs) { return bs->size; }

bool cb_bitset_test(bitset_t *bs, size_t idx) {
  return bs->flip ^
         ((bs->array[__bitset_byte(idx)] & __bitset_bit_mask(idx)) != 0);
}

bool cb_bitset_any(bitset_t *bs) {
  return (bs->flip ? (bs->count != bs->size) : (bs->count != 0));
}

bool cb_bitset_none(bitset_t *bs) { return !(cb_bitset_any(bs)); }

bool cb_bitset_all(bitset_t *bs) {
  return (bs->flip ? (bs->count == 0) : (bs->count == bs->size));
}

void cb_bitset_set(bitset_t *bs, size_t idx, bool value) {
  bool flip_value = bs->flip ? !value : value;
  size_t previous_count = __builtin_popcount(bs->array[__bitset_byte(idx)]);
  if (flip_value) {
    bs->array[__bitset_byte(idx)] |= __bitset_bit_mask(idx);
  } else {
    bs->array[__bitset_byte(idx)] &= ~__bitset_bit_mask(idx);
  }
  bs->count +=
      (__builtin_popcount(bs->array[__bitset_byte(idx)]) - previous_count);
}

void cb_bitset_reset(bitset_t *bs) {
  memset(bs->array, 0, __bitset_size(bs->size));
  bs->flip = false;
  bs->count = 0;
}

void cb_bitset_flip(bitset_t *bs) { bs->flip = !(bs->flip); }

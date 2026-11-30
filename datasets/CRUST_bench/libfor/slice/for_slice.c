/* Verbatim excerpt of c/for.c (size computation) and c/for-gen.c (the bit-width-0 kernels).
 * The INLINE / CLZ / METADATA macros are copied from for.c (GCC branch). Excluded: everything
 * that dispatches through the static tables of function pointers (for_pack32[bits] ...),
 * reads or writes uint32_t words through a uint8_t buffer (`*(uint32_t *)(out + 0) = m`,
 * `uint32_t *in32 = (uint32_t *)in`: type punning) or memcpy's a uint32_t into bytes (all
 * packN_* / unpackN_* / linsearchN_* with N >= 1). Only //@ requires annotations are added
 * (they restate the C `assert`s and the buffer sizes). */
#include <stdint.h>
#include <assert.h>

#define METADATA 5  /* size of metadata overhead */
#  define INLINE inline
#  define CLZ __builtin_clz

/* ---- for-gen.c: bit width 0 ---- */

//@ requires valid(out, 8)
static uint32_t
unpack0_8(uint32_t base, const uint8_t *in, uint32_t *out) {
  int k;
  (void)in;
  for (k = 0; k < 8; ++k) {
    out[k] = base;
  }
  return 0;
}

//@ requires valid(in, length)
static uint32_t
pack0_x(uint32_t base, const uint32_t *in, uint8_t *out, uint32_t length) {
  (void)base;
  (void)in;
  (void)out;
  (void)length;
  return 0;
}

//@ requires valid(out, length)
static uint32_t
unpack0_x(uint32_t base, const uint8_t *in, uint32_t *out, uint32_t length) {
  uint32_t k;
  (void)in;
  for (k = 0; k < length; ++k) {
    out[k] = base;
  }
  return 0;
}

//@ requires valid(found, 1)
static uint32_t
linsearch0_x(uint32_t base, const uint8_t *in, uint32_t length, uint32_t value,
                int *found) {
  (void)in;
  if (base == value && length > 0)
    *found = 0;
  return 0;
}

/* ---- for.c ---- */

static INLINE uint32_t
required_bits(const uint32_t v)
{
  return v == 0 ? 0 : 32 - CLZ(v);
}

//@ requires bits <= 32
uint32_t
for_compressed_size_bits(uint32_t length, uint32_t bits)
{
  uint32_t c = 0;
  uint32_t b;

  assert(bits <= 32);

  /* each block is byte-aligned */
  if (length >= 32) {
    b = length / 32;
    c += ((b * 32 * bits) + 7) / 8;
    length %= 32;
  }

  if (length >= 16) {
    b = length / 16;
    c += ((b * 16 * bits) + 7) / 8;
    length %= 16;
  }

  if (length >= 8) {
    b = length / 8;
    c += ((b * 8 * bits) + 7) / 8;
    length %= 8;
  }

  return c + ((length * bits) + 7) / 8;
}

//@ requires valid(in, length)
uint32_t
for_compressed_size_unsorted(const uint32_t *in, uint32_t length)
{
  uint32_t i, b, m, M;

  if (length == 0)
    return 0;

  /* calculate min/max */
  m = in[0];
  M = m;

  for (i = 1; i < length; i++) {
    if (in[i] < m)
      m = in[i];
    if (in[i] > M)
      M = in[i];
  }

  /* calculate the bits */
  b = required_bits(M - m);

  return METADATA + for_compressed_size_bits(length, b);
}

//@ requires valid(in, length)
uint32_t
for_compressed_size_sorted(const uint32_t *in, uint32_t length)
{
  uint32_t b, m, M;

  if (length == 0)
    return 0;

  /* calculate min/max */
  m = in[0];
  M = in[length - 1];

  /* calculate the bits */
  b = required_bits(M - m);

  return METADATA + for_compressed_size_bits(length, b);
}

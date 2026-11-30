/* Verbatim excerpt of c/carrays.h and c/carrays.c: gca_roundup32, gca_roundup64, SWAP,
 * gca_calc_GCD. The void* array functions are in carrays_voidptr.c (not checkable, NOTES.md).
 * Only //@ requires annotations are added, plus one deviation in SWAP (marked below). */
#include <string.h>

static inline uint32_t gca_roundup32(uint32_t x) {
  return (--x, x|=x>>1, x|=x>>2, x|=x>>4, x|=x>>8, x|=x>>16, ++x);
}

static inline uint64_t gca_roundup64(uint64_t x) {
  return (--x, x|=x>>1, x|=x>>2, x|=x>>4, x|=x>>8, x|=x>>16, x|=x>>32, ++x);
}

/* DEVIATION: the original is `__typeof(x) _tmp` (GNU typeof, rejected by the C parser);
 * its only use in the slice is SWAP(a,b) on uint32_t, so the type is written out. */
#ifndef SWAP
  #define SWAP(x,y) do { uint32_t _tmp = (x); (x) = (y); (y) = _tmp; } while(0)
#endif

// Get Greatest Common Divisor using binary GCD algorithm
// http://en.wikipedia.org/wiki/Binary_GCD_algorithm
uint32_t gca_calc_GCD(uint32_t a, uint32_t b)
{
  uint32_t shift;

  if(a == 0) return b;
  if(b == 0) return a;

  // Find power of two divisor
  for(shift = 0; ((a | b) & 1) == 0; shift++) { a >>= 1; b >>= 1; }

  // Remove remaining factors of two from a - they are not common
  while((a & 1) == 0) a >>= 1;

  do
  {
    // Remove remaining factors of two from b - they are not common
    while((b & 1) == 0) b >>= 1;

    if(a > b) { SWAP(a,b); }
    b = b - a;
  }
  while(b != 0);

  return a << shift;
}

/* Verbatim excerpt of c/fft.c: the integer helpers. The front end undefines __GNUC__, so
 * the portable (#else) definition of fft_clz is the one CRUST-bench's C uses there; it is
 * copied here (the GNU branch is a _Generic over __builtin_clz*, same meaning for n != 0).
 * Excluded: rader, rader_inplace, fft_raw, fft, fft_inplace and the FFT_COMPLEX_* macros
 * (struct fft_complex has float fields; cos/sin). Only //@ requires are added. */

#define INTBITS(t)  (sizeof (t) * CHAR_BIT)

//@ requires n != 0
static inline size_t fft_clz(size_t n) {
  size_t count = 1;
  size_t half = INTBITS(size_t) / 2;
  do {
    while (!(n >> half))
      half >>= 1;
    n >>= half;
    count += half;
  } while (half >>= 1);
  return INTBITS(size_t) - count;
}

static inline size_t next_reversed_n(size_t reversed_n, size_t shift) {
  reversed_n <<= shift;
  size_t count_leading_ones = fft_clz(~reversed_n);
  reversed_n <<= count_leading_ones;  /* remove leading ones */
  reversed_n |= (size_t)1 << (INTBITS(size_t) - 1);
  reversed_n >>= (shift + count_leading_ones);
  return reversed_n;
}

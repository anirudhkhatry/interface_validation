/* CBMC harness unit for quickSort (not part of the project).
 *
 * The checker's declaration front end (cfront) has no floating-point types: every function with a
 * `float` in its signature is skipped ("type float"), on the CBMC back end too. quickSort only
 * *reads* `fit` (it sorts the index array `input` by fit[input[i]]), so this wrapper passes the
 * floats as their IEEE-754 bit patterns (`uint32_t`, Rust f32::to_bits, a bijection) and the real
 * quickSort reads them back as `float` (CBMC models the reinterpretation bit-exactly).
 * sort.c is included verbatim; the #include line is invisible to cfront (it blanks includes). */
#include <stdint.h>
#include "../c/general/sort.c"

void quickSort_bits(uint32_t *fit, int *input, int length) {
  quickSort((float *) fit, input, length);
}

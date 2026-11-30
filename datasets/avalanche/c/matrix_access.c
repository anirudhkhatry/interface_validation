/* matrix_access.c — wave 3 (CBMC) addition, not part of CRUST-bench's C.
 * The RBench methods `Matrix::matrix_get` / `Matrix::matrix_set` correspond to the C macros
 * MATRIX_GET / MATRIX_SET of avalanche.h; these two functions are those macros, unchanged,
 * so that they can be selected and checked as functions. */
#include "avalanche.h"

double matrix_get(const matrix_t *M, size_t row, size_t col)
{
    return MATRIX_GET(M, row, col);
}

void matrix_set(matrix_t *M, size_t row, size_t col, double val)
{
    MATRIX_SET(M, row, col, val);
}

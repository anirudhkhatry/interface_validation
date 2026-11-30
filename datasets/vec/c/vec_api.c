/* Instantiations of rxi/vec's public macro API (vec.h) at T = int (vec_int_t), one C function per
 * RBench function (not part of CRUST-bench's C; added for the CBMC back end, whose harnesses cannot
 * generate the `char **data` arguments of the vec_*_ functions directly). Each body is exactly the
 * macro of vec.h: `vec_unpack_(v)` passes &v->data, &v->length, &v->capacity, sizeof(int). */
#include "vec.h"

int vec_int_insert(vec_int_t *v, int idx, int val) { return vec_insert(v, idx, val); }
void vec_int_splice(vec_int_t *v, int start, int count) { vec_splice(v, start, count); }
void vec_int_swapsplice(vec_int_t *v, int start, int count) { vec_swapsplice(v, start, count); }
int vec_int_reserve_po2(vec_int_t *v, int n) { return vec_reserve_po2_(vec_unpack_(v), n); }
int vec_int_expand(vec_int_t *v) { return vec_expand_(vec_unpack_(v)); }
int vec_int_reserve(vec_int_t *v, int n) { return vec_reserve(v, n); }
int vec_int_compact(vec_int_t *v) { return vec_compact(v); }
void vec_int_swap(vec_int_t *v, int idx1, int idx2) { vec_swap(v, idx1, idx2); }

/* spec_helpers.h -- C implementations of the contract language's specification terms.
 *
 * Used by the CBMC back end (docs/cbmc_backend_plan.md, workstream W1-spec) inside generated
 * harnesses. Every helper agrees bit for bit with the z3 semantics (semadapt/spec.py,
 * semadapt/semantics.py, semadapt/values.py) on every input; tests/test_cbmc_spec.py checks this
 * (exhaustively on small inputs with gcc, and by CBMC against naive specifications for n <= 6).
 * Documentation: docs/milestones/CBMC_spec.md.
 *
 * Header only, C99 plus the GCC/CBMC extension `__int128`. No libc beyond <stddef.h>,
 * <stdint.h>, <stdbool.h>. Every loop is bounded by a length argument (CBMC unwinds it).
 *
 * For each element type T in {u8, i8, u16, i16, u32, i32, u64, i64} (C type sa_ctype_T =
 * uint8_t ... int64_t) this header defines:
 *
 *   struct seq_T { const ctype *p; size_t len; };            a read-only view (p[0..len))
 *   struct seq_T sa_seq_T(const ctype *p, size_t len);        build a view
 *
 *   size_t   sa_lz_T(const ctype *p, size_t n);               LZ: number of leading zeros
 *   __int128 sa_sum_T(const ctype *p, size_t n);              Sum: exact, elements sign/zero-extended
 *   size_t   sa_count_T(const ctype *p, size_t n, ctype v);   Count(s, v)
 *   bool     sa_seq_eq_T(p1, n1, p2, n2);                     s1 == s2 (same length, same elements)
 *   bool     sa_set_eq_T(p1, n1, p2, n2);                     Set(s1) == Set(s2)
 *   bool     sa_mset_eq_T(p1, n1, p2, n2);                    Sorted(s1) == Sorted(s2) (permutations)
 *   bool     sa_sorted_T(const ctype *p, size_t n);           s is ascending (signedness of T)
 *   bool     sa_sorted_eq_T(p1, n1, p2, n2);                  Sorted(s1) == s2 (s2 ascending permutation)
 *   struct seq_T sa_strip_T(const ctype *p, size_t n);        Strip(s): view (p + lz, n - lz)
 *   struct seq_T sa_init_T(const ctype *p, size_t n);         Init(s):  view (p, n ? n - 1 : 0)
 *   size_t   sa_reverse_T(const ctype *src, size_t n, ctype *dst);       Reverse(s): copy, returns n
 *   size_t   sa_push_T(const ctype *src, size_t n, ctype x, ctype *dst); Push(s, x): copy, returns n + 1
 *
 * and, for each helper, a variant on views with suffix `_seq` (e.g. sa_sum_seq_T(struct seq_T s),
 * sa_seq_eq_seq_T(struct seq_T a, struct seq_T b), sa_reverse_seq_T(struct seq_T s, ctype *dst)
 * returning the view (dst, n)).
 *
 * Calling conventions:
 *  - (p, n): p points to n readable elements; p may be anything (also NULL) when n == 0.
 *  - Reverse / Push write into a caller-provided buffer dst that must not overlap src and has
 *    room for n (Reverse) resp. n + 1 (Push) elements; the result length is returned.
 *  - Strip / Init return views into the argument's storage (no copy), as the z3 semantics do.
 *  - Push's x has the element type: the caller converts it first (the z3 semantics converts
 *    x with convert_int to the element type, i.e. truncation / C conversion).
 *  - Sum returns the 128-bit two's-complement value of the exact sum (accumulated in
 *    unsigned __int128, i.e. modulo 2^128, exactly like the z3 term; it never wraps for
 *    n < 2^63, and for unsigned 64-bit elements not before n >= 2^63 either).
 *  - Count and LZ return size_t (64 bits, as the z3 BV64 result).
 *
 * Multiple inclusion: the header has an include guard; each `struct seq_T` is additionally
 * guarded by SA_SEQ_T_DEFINED (e.g. SA_SEQ_u8_DEFINED), so a harness that already defines
 * `struct seq_u8` must define SA_SEQ_u8_DEFINED too, and a harness that wants to define it
 * after including this header can test the macro.
 */
#ifndef SA_SPEC_HELPERS_H
#define SA_SPEC_HELPERS_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define SA_SEQ_STRUCT(T, CT) struct seq_##T { const CT *p; size_t len; };

#ifndef SA_SEQ_u8_DEFINED
#define SA_SEQ_u8_DEFINED
SA_SEQ_STRUCT(u8, uint8_t)
#endif
#ifndef SA_SEQ_i8_DEFINED
#define SA_SEQ_i8_DEFINED
SA_SEQ_STRUCT(i8, int8_t)
#endif
#ifndef SA_SEQ_u16_DEFINED
#define SA_SEQ_u16_DEFINED
SA_SEQ_STRUCT(u16, uint16_t)
#endif
#ifndef SA_SEQ_i16_DEFINED
#define SA_SEQ_i16_DEFINED
SA_SEQ_STRUCT(i16, int16_t)
#endif
#ifndef SA_SEQ_u32_DEFINED
#define SA_SEQ_u32_DEFINED
SA_SEQ_STRUCT(u32, uint32_t)
#endif
#ifndef SA_SEQ_i32_DEFINED
#define SA_SEQ_i32_DEFINED
SA_SEQ_STRUCT(i32, int32_t)
#endif
#ifndef SA_SEQ_u64_DEFINED
#define SA_SEQ_u64_DEFINED
SA_SEQ_STRUCT(u64, uint64_t)
#endif
#ifndef SA_SEQ_i64_DEFINED
#define SA_SEQ_i64_DEFINED
SA_SEQ_STRUCT(i64, int64_t)
#endif

#define SA_DEFINE_HELPERS(T, CT)                                                              \
typedef CT sa_ctype_##T;                                                                      \
                                                                                              \
static inline struct seq_##T sa_seq_##T(const CT *p, size_t len)                              \
{ struct seq_##T s; s.p = p; s.len = len; return s; }                                         \
                                                                                              \
/* LZ(s): the index of the first nonzero element, n if there is none. */                      \
static inline size_t sa_lz_##T(const CT *p, size_t n)                                         \
{ size_t i; for (i = 0; i < n; i++) { if (p[i] != 0) return i; } return n; }                  \
                                                                                              \
/* Sum(s) = sum of ext(s[i]) over 128 bits (ext: sign- or zero-extension of the element). */  \
static inline __int128 sa_sum_##T(const CT *p, size_t n)                                      \
{ unsigned __int128 acc = 0; size_t i;                                                        \
  for (i = 0; i < n; i++) acc += (unsigned __int128)(__int128)p[i];                           \
  return (__int128)acc; }                                                                     \
                                                                                              \
/* Count(s, v) = |{ i < n : s[i] == v }|. */                                                  \
static inline size_t sa_count_##T(const CT *p, size_t n, CT v)                                \
{ size_t c = 0, i; for (i = 0; i < n; i++) { if (p[i] == v) c++; } return c; }                \
                                                                                              \
/* s1 == s2: n1 == n2 and s1[k] == s2[k] for every k < n1. */                                 \
static inline bool sa_seq_eq_##T(const CT *p1, size_t n1, const CT *p2, size_t n2)            \
{ size_t i; if (n1 != n2) return false;                                                       \
  for (i = 0; i < n1; i++) { if (p1[i] != p2[i]) return false; } return true; }               \
                                                                                              \
/* every element of s1 occurs in s2 */                                                        \
static inline bool sa_subset_##T(const CT *p1, size_t n1, const CT *p2, size_t n2)            \
{ size_t i, j; for (i = 0; i < n1; i++) { bool found = false;                                 \
    for (j = 0; j < n2; j++) { if (p2[j] == p1[i]) { found = true; break; } }                 \
    if (!found) return false; } return true; }                                                \
                                                                                              \
/* Set(s1) == Set(s2): mutual inclusion (lengths may differ). */                              \
static inline bool sa_set_eq_##T(const CT *p1, size_t n1, const CT *p2, size_t n2)            \
{ return sa_subset_##T(p1, n1, p2, n2) && sa_subset_##T(p2, n2, p1, n1); }                    \
                                                                                              \
/* Sorted(s1) == Sorted(s2): n1 == n2 and Count(s1, s1[i]) == Count(s2, s1[i]) for i < n1. */ \
static inline bool sa_mset_eq_##T(const CT *p1, size_t n1, const CT *p2, size_t n2)           \
{ size_t i; if (n1 != n2) return false;                                                       \
  for (i = 0; i < n1; i++) {                                                                  \
    if (sa_count_##T(p1, n1, p1[i]) != sa_count_##T(p2, n2, p1[i])) return false; }           \
  return true; }                                                                              \
                                                                                              \
/* s is ascending: s[i] <= s[i+1] for i + 1 < n (signed or unsigned order of T). */           \
static inline bool sa_sorted_##T(const CT *p, size_t n)                                       \
{ size_t i; for (i = 0; i + 1 < n; i++) { if (p[i] > p[i + 1]) return false; } return true; } \
                                                                                              \
/* Sorted(s1) == s2 (a plain Vec compared with a Sorted term): s2 is an ascending          */ \
/* permutation of s1. */                                                                      \
static inline bool sa_sorted_eq_##T(const CT *p1, size_t n1, const CT *p2, size_t n2)         \
{ return sa_mset_eq_##T(p1, n1, p2, n2) && sa_sorted_##T(p2, n2); }                           \
                                                                                              \
/* Strip(s) = (p + LZ(s), n - LZ(s)): a view; all zeros give the empty view (p + n, 0). */    \
static inline struct seq_##T sa_strip_##T(const CT *p, size_t n)                              \
{ size_t k = sa_lz_##T(p, n); return sa_seq_##T(n ? p + k : p, n - k); }                      \
                                                                                              \
/* Init(s) = (p, n - 1) if n > 0, else (p, 0): a view. */                                     \
static inline struct seq_##T sa_init_##T(const CT *p, size_t n)                               \
{ return sa_seq_##T(p, n ? n - 1 : 0); }                                                      \
                                                                                              \
/* Reverse(s): dst[k] = src[n-1-k] for k < n; dst must not overlap src. Returns n. */         \
static inline size_t sa_reverse_##T(const CT *src, size_t n, CT *dst)                         \
{ size_t k; for (k = 0; k < n; k++) dst[k] = src[n - 1 - k]; return n; }                      \
                                                                                              \
/* Push(s, x): dst[k] = src[k] for k < n, dst[n] = x; dst has room for n + 1 and must not  */ \
/* overlap src (dst == src is allowed: then only dst[n] is written). Returns n + 1. */        \
static inline size_t sa_push_##T(const CT *src, size_t n, CT x, CT *dst)                      \
{ size_t k; if (dst != src) { for (k = 0; k < n; k++) dst[k] = src[k]; }                      \
  dst[n] = x; return n + 1; }                                                                 \
                                                                                              \
/* ---- the same on views ---- */                                                             \
static inline size_t sa_lz_seq_##T(struct seq_##T s) { return sa_lz_##T(s.p, s.len); }        \
static inline __int128 sa_sum_seq_##T(struct seq_##T s) { return sa_sum_##T(s.p, s.len); }    \
static inline size_t sa_count_seq_##T(struct seq_##T s, CT v)                                 \
{ return sa_count_##T(s.p, s.len, v); }                                                       \
static inline bool sa_seq_eq_seq_##T(struct seq_##T a, struct seq_##T b)                      \
{ return sa_seq_eq_##T(a.p, a.len, b.p, b.len); }                                             \
static inline bool sa_set_eq_seq_##T(struct seq_##T a, struct seq_##T b)                      \
{ return sa_set_eq_##T(a.p, a.len, b.p, b.len); }                                             \
static inline bool sa_mset_eq_seq_##T(struct seq_##T a, struct seq_##T b)                     \
{ return sa_mset_eq_##T(a.p, a.len, b.p, b.len); }                                            \
static inline bool sa_sorted_seq_##T(struct seq_##T s) { return sa_sorted_##T(s.p, s.len); }  \
static inline bool sa_sorted_eq_seq_##T(struct seq_##T a, struct seq_##T b)                   \
{ return sa_sorted_eq_##T(a.p, a.len, b.p, b.len); }                                          \
static inline struct seq_##T sa_strip_seq_##T(struct seq_##T s)                               \
{ return sa_strip_##T(s.p, s.len); }                                                          \
static inline struct seq_##T sa_init_seq_##T(struct seq_##T s)                                \
{ return sa_init_##T(s.p, s.len); }                                                           \
static inline struct seq_##T sa_reverse_seq_##T(struct seq_##T s, CT *dst)                    \
{ return sa_seq_##T(dst, sa_reverse_##T(s.p, s.len, dst)); }                                  \
static inline struct seq_##T sa_push_seq_##T(struct seq_##T s, CT x, CT *dst)                 \
{ return sa_seq_##T(dst, sa_push_##T(s.p, s.len, x, dst)); }

SA_DEFINE_HELPERS(u8, uint8_t)
SA_DEFINE_HELPERS(i8, int8_t)
SA_DEFINE_HELPERS(u16, uint16_t)
SA_DEFINE_HELPERS(i16, int16_t)
SA_DEFINE_HELPERS(u32, uint32_t)
SA_DEFINE_HELPERS(i32, int32_t)
SA_DEFINE_HELPERS(u64, uint64_t)
SA_DEFINE_HELPERS(i64, int64_t)

#endif /* SA_SPEC_HELPERS_H */

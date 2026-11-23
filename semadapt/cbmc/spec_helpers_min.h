/* Minimal C implementations of the spec terms (semadapt/spec.py, semantics.py), with the names and
 * signatures of docs/cbmc_backend_plan.md. Placeholder for W1-spec's spec_helpers.h, which replaces
 * it (the harness includes spec_helpers.h when it exists, else this file).
 *
 *   sa_lz_T(p, n)          number of leading zeros of p[0:n]            (spec LZ)
 *   sa_sum_T(p, n)         exact sum of p[0:n] as __int128              (Sum)
 *   sa_count_T(p, n, v)    number of positions of p[0:n] holding v      (Count)
 *   sa_seq_eq_T(...)       equal lengths and elements                   (val_eq on sequences)
 *   sa_set_eq_T(...)       every element of each occurs in the other    (Set(s) == Set(t))
 *   sa_mset_eq_T(...)      equal lengths, every element equally often   (Sorted(s) == Sorted(t))
 *   sa_sorted_T(p, n)      ascending                                    (s == Sorted(t): with mset_eq)
 */
#ifndef SA_SPEC_HELPERS_H
#define SA_SPEC_HELPERS_H
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

#define SA_SPEC_DEF(T, CT)                                                                     \
static size_t sa_lz_##T(const CT *p, size_t n) {                                               \
    size_t i = 0;                                                                              \
    while (i < n && p[i] == 0) i++;                                                            \
    return i;                                                                                  \
}                                                                                              \
static __int128 sa_sum_##T(const CT *p, size_t n) {                                            \
    __int128 s = 0;                                                                            \
    for (size_t i = 0; i < n; i++) s += (__int128)p[i];                                        \
    return s;                                                                                  \
}                                                                                              \
static size_t sa_count_##T(const CT *p, size_t n, CT v) {                                      \
    size_t c = 0;                                                                              \
    for (size_t i = 0; i < n; i++) c += (p[i] == v);                                           \
    return c;                                                                                  \
}                                                                                              \
static bool sa_seq_eq_##T(const CT *p1, size_t n1, const CT *p2, size_t n2) {                  \
    if (n1 != n2) return 0;                                                                    \
    for (size_t i = 0; i < n1; i++) if (p1[i] != p2[i]) return 0;                              \
    return 1;                                                                                  \
}                                                                                              \
static bool sa_subset_##T(const CT *p1, size_t n1, const CT *p2, size_t n2) {                  \
    for (size_t i = 0; i < n1; i++) if (sa_count_##T(p2, n2, p1[i]) == 0) return 0;            \
    return 1;                                                                                  \
}                                                                                              \
static bool sa_set_eq_##T(const CT *p1, size_t n1, const CT *p2, size_t n2) {                  \
    return sa_subset_##T(p1, n1, p2, n2) && sa_subset_##T(p2, n2, p1, n1);                     \
}                                                                                              \
static bool sa_mset_eq_##T(const CT *p1, size_t n1, const CT *p2, size_t n2) {                 \
    if (n1 != n2) return 0;                                                                    \
    for (size_t i = 0; i < n1; i++)                                                            \
        if (sa_count_##T(p1, n1, p1[i]) != sa_count_##T(p2, n2, p1[i])) return 0;              \
    return 1;                                                                                  \
}                                                                                              \
static bool sa_sorted_##T(const CT *p, size_t n) {                                             \
    for (size_t i = 0; i + 1 < n; i++) if (p[i] > p[i + 1]) return 0;                          \
    return 1;                                                                                  \
}

SA_SPEC_DEF(u8, uint8_t)
SA_SPEC_DEF(i8, int8_t)
SA_SPEC_DEF(u16, uint16_t)
SA_SPEC_DEF(i16, int16_t)
SA_SPEC_DEF(u32, uint32_t)
SA_SPEC_DEF(i32, int32_t)
SA_SPEC_DEF(u64, uint64_t)
SA_SPEC_DEF(i64, int64_t)
#endif

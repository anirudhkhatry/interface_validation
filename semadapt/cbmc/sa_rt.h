/* Run-time support of the CBMC harnesses (semadapt/cbmc/harness.py): sequence views
 * `struct seq_T { const T *p; size_t len; }` (translate.py), sequence re-encodings as copies into
 * fresh buffers (semantics.py `_reencode`), validity, allocation. Included after the project's C
 * sources and the spec helpers. Every function is total on valid views. */
#ifndef SA_RT_H
#define SA_RT_H
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

typedef struct { char u; } sa_unit;
typedef struct { uint64_t lo, hi; } sa_range;

/* harness-owned allocation: never fails (harness memory is not the C program's) */
static void *sa_rt_alloc(size_t bytes) {
    void *p = malloc(bytes);
    __CPROVER_assume(p != 0);
    return p;
}

/* the pre-state snapshot of a whole input block (p is its start): not through memcpy, whose model
   is replaced by a bounded byte loop (sa_builtins.h) */
static void *sa_rt_copy(const void *p, size_t bytes) {
    void *q = sa_rt_alloc(bytes);
    if (bytes) __CPROVER_array_copy((char *)q, (char *)p);
    return q;
}

/* ValidRegion(p, n) for elements of `elem` bytes: non-NULL, inside a live object (no size overflow) */
static bool sa_rt_valid(const void *p, uint64_t n, size_t elem) {
    return p != 0 && n <= SIZE_MAX / elem && __CPROVER_r_ok(p, n * elem);
}

/* CStr(p) is defined: p points into a live object holding a NUL at or after p */
static bool sa_rt_cstr_valid(const void *p) {
    if (p == 0 || !__CPROVER_r_ok(p, 1)) return 0;
    size_t room = __CPROVER_OBJECT_SIZE(p) - __CPROVER_POINTER_OFFSET(p);
    const char *s = (const char *)p;
    for (size_t i = 0; i < room; i++) if (s[i] == 0) return 1;
    return 0;
}

/* Disjoint(p1[0:n1], p2[0:n2]): different objects, or non-overlapping byte ranges */
static bool sa_rt_disjoint(const void *p1, uint64_t n1, size_t e1, const void *p2, uint64_t n2, size_t e2) {
    if (!__CPROVER_same_object(p1, p2)) return 1;
    uint64_t o1 = __CPROVER_POINTER_OFFSET(p1), o2 = __CPROVER_POINTER_OFFSET(p2);
    return o1 + n1 * e1 <= o2 || o2 + n2 * e2 <= o1;
}

/* sequence views (shared convention, docs/cbmc_backend_plan.md); spec_helpers.h (W1-spec) may
   define them first, guarded by SA_SEQ_<T>_DEFINED */
#define SA_SEQ_TYPE(T, CT) struct seq_##T { const CT *p; size_t len; };
#ifndef SA_SEQ_u8_DEFINED
#define SA_SEQ_u8_DEFINED
SA_SEQ_TYPE(u8, uint8_t)
#endif
#ifndef SA_SEQ_i8_DEFINED
#define SA_SEQ_i8_DEFINED
SA_SEQ_TYPE(i8, int8_t)
#endif
#ifndef SA_SEQ_u16_DEFINED
#define SA_SEQ_u16_DEFINED
SA_SEQ_TYPE(u16, uint16_t)
#endif
#ifndef SA_SEQ_i16_DEFINED
#define SA_SEQ_i16_DEFINED
SA_SEQ_TYPE(i16, int16_t)
#endif
#ifndef SA_SEQ_u32_DEFINED
#define SA_SEQ_u32_DEFINED
SA_SEQ_TYPE(u32, uint32_t)
#endif
#ifndef SA_SEQ_i32_DEFINED
#define SA_SEQ_i32_DEFINED
SA_SEQ_TYPE(i32, int32_t)
#endif
#ifndef SA_SEQ_u64_DEFINED
#define SA_SEQ_u64_DEFINED
SA_SEQ_TYPE(u64, uint64_t)
#endif
#ifndef SA_SEQ_i64_DEFINED
#define SA_SEQ_i64_DEFINED
SA_SEQ_TYPE(i64, int64_t)
#endif

#define SA_RT_DEF(T, CT)                                                                       \
static struct seq_##T sa_rt_strip_##T(struct seq_##T s) {                                      \
    size_t z = sa_lz_##T(s.p, s.len);                                                          \
    struct seq_##T r = { s.p + z, s.len - z };                                                 \
    return r;                                                                                  \
}                                                                                              \
static struct seq_##T sa_rt_init_##T(struct seq_##T s) {                                       \
    struct seq_##T r = { s.p, s.len ? s.len - 1 : 0 };                                         \
    return r;                                                                                  \
}                                                                                              \
static struct seq_##T sa_rt_reverse_##T(struct seq_##T s) {                                    \
    CT *b = (CT *)sa_rt_alloc((s.len + 1) * sizeof(CT));                                       \
    for (size_t i = 0; i < s.len; i++) b[i] = s.p[s.len - 1 - i];                              \
    struct seq_##T r = { b, s.len };                                                           \
    return r;                                                                                  \
}                                                                                              \
static struct seq_##T sa_rt_push_##T(struct seq_##T s, CT x) {                                 \
    CT *b = (CT *)sa_rt_alloc((s.len + 1) * sizeof(CT));                                      \
    for (size_t i = 0; i < s.len; i++) b[i] = s.p[i];                                          \
    b[s.len] = x;                                                                              \
    struct seq_##T r = { b, s.len + 1 };                                                       \
    return r;                                                                                  \
}                                                                                              \
/* FrameOutside(p, n): the object behind p (post-state) equals its pre-state copy `pre`        \
   (sa_pre(p)) outside p[0:n] */                                                               \
static bool sa_rt_frame_outside_##T(const CT *p, const CT *pre, uint64_t n) {                 \
    if (p == 0 || pre == p) return 1;                                                          \
    size_t off = __CPROVER_POINTER_OFFSET(p) / sizeof(CT);                                     \
    size_t size = __CPROVER_OBJECT_SIZE(p) / sizeof(CT);                                       \
    const CT *b = p - off, *b0 = pre - off;                                                    \
    for (size_t k = 0; k < size; k++)                                                          \
        if ((uint64_t)(k - off) >= n && b[k] != b0[k]) return 0;                               \
    return 1;                                                                                  \
}

SA_RT_DEF(u8, uint8_t)
SA_RT_DEF(i8, int8_t)
SA_RT_DEF(u16, uint16_t)
SA_RT_DEF(i16, int16_t)
SA_RT_DEF(u32, uint32_t)
SA_RT_DEF(i32, int32_t)
SA_RT_DEF(u64, uint64_t)
SA_RT_DEF(i64, int64_t)
#endif

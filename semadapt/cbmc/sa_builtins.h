/* Models of GCC builtins CBMC 6.7 has no body for (included before the project's sources by
 * harness.py). A call to a function without a body makes a harness inconclusive (checks_cbmc.py),
 * so every builtin the C uses needs a model here or in CBMC. */
#ifndef SA_BUILTINS_H
#define SA_BUILTINS_H
static int __builtin_parity(unsigned int x) {
    x ^= x >> 16; x ^= x >> 8; x ^= x >> 4; x ^= x >> 2; x ^= x >> 1;
    return (int)(x & 1u);
}
static int __builtin_parityl(unsigned long x) {
    return __builtin_parity((unsigned int)x ^ (unsigned int)(x >> 32));
}
static int __builtin_parityll(unsigned long long x) {
    return __builtin_parity((unsigned int)x ^ (unsigned int)(x >> 32));
}

/* memcpy / memmove: CBMC 6.7's own models (a VLA copy + __CPROVER_array_replace) return wrong contents
 * when source and destination are *different* heap blocks of different symbolic sizes (e.g.
 * a = malloc(j * 8), d = malloc(k * 8), memcpy(d, a, k * 8), 1 <= k <= j <= 3, can leave d[0] != a[0];
 * measured, docs/milestones/CBMC_core.md). Across blocks the copy is a byte loop (unwound up to
 * `--unwindset memcpy.0:M,memmove.0:M`, runner.py); within one block (memmove's usual use) it is
 * CBMC's own construction, which is exact there and much cheaper. Undefined behaviour inside these
 * models is reported as the C's (checks_cbmc.py). */
void *memcpy(void *dst, const void *src, size_t n) {
    unsigned char *d = (unsigned char *)dst;
    const unsigned char *s = (const unsigned char *)src;
    for (size_t i = 0; i < n; i++) d[i] = s[i];
    return dst;
}
void *memmove(void *dst, const void *src, size_t n) {
    if (n > 0 && __CPROVER_same_object(dst, src)) {
        char tmp[n];
        __CPROVER_array_copy(tmp, (char *)src);
        __CPROVER_array_replace((char *)dst, tmp);
        return dst;
    }
    unsigned char *d = (unsigned char *)dst;
    const unsigned char *s = (const unsigned char *)src;
    for (size_t i = 0; i < n; i++) d[i] = s[i];
    return dst;
}
#endif

/* Verbatim excerpt of c/clhash.c: the xorshift128+ generator used by
 * get_random_key_for_clhash. Neither function has an RBench counterpart (RBench exposes only
 * clhash, get_random_key_for_clhash and ClHasher); their Rust signatures are chosen here.
 * Excluded: clhash and its helpers (SSE/CLMUL intrinsics, __m128i), get_random_key_for_clhash
 * (posix_memalign(void **), u64 words returned as Vec<u8>), fmix64 (only under BITMIX). */
struct xorshift128plus_key_s {
    uint64_t part1;
    uint64_t part2;
};

typedef struct xorshift128plus_key_s xorshift128plus_key_t;

//@ requires valid(key, 1)
static inline void xorshift128plus_init(uint64_t key1, uint64_t key2, xorshift128plus_key_t *key) {
    key->part1 = key1;
    key->part2 = key2;
}

/*
Return a new 64-bit random number
*/
//@ requires valid(key, 1)
uint64_t xorshift128plus(xorshift128plus_key_t * key) {
    uint64_t s1 = key->part1;
    const uint64_t s0 = key->part2;
    key->part1 = s0;
    s1 ^= s1 << 23; // a
    key->part2 = s1 ^ s0 ^ (s1 >> 18) ^ (s0 >> 5); // b, c
    return key->part2 + s0;
}

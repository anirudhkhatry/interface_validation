/* Verbatim excerpt of c/hamta.c: the FNV-1 byte hash and the per-level symbol extraction.
 * The 64-bit branch of the #if is kept (the platform the RBench constants describe:
 * CHUNK_SIZE 6, 64-bit FNV constants). UINTPTR_MAX (stdint.h) is inlined because includes
 * are stripped. Only //@ requires are added. */
#define CHUNK_SIZE 6
#define FNV_BASE 14695981039346656037
#define FNV_PRIME 1099511628211
#define UINTPTR_MAX 0xffffffffffffffffUL

// FNV-1 Hash function
//@ requires valid(key, len)
unsigned int hamt_fnv1_hash(void *key, size_t len) {
    unsigned int hash = FNV_BASE;
    for (size_t i = 0; i < len; i++) {
        hash *= FNV_PRIME;
        hash ^= ((char*) key)[i];
    }
    return hash;
}

//@ requires lvl >= 0 && lvl <= 5
int hamt_get_symbol(unsigned int hash, int lvl) {
    int left = lvl * CHUNK_SIZE;
    int left_plus_chunk = left + CHUNK_SIZE;
    int right = 32 - left_plus_chunk;
    if (left_plus_chunk > 32)
        right = 0;

    unsigned int symbol = hash << left;
    // UINTPTR_MAX is 0xffffffff on 32bit and 0xffffffffffffffff
    assert((symbol & UINTPTR_MAX) == symbol);
    symbol >>= (right + left);

    // assert(symbol < 32);
    return symbol;
}

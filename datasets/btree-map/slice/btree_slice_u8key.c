/* VARIANT of slice/btree_slice.c: the only change is `void* key` -> `uint8_t* key` in
 * calc_key_hash (the body immediately casts key to uint8_t*, so behaviour is identical); the
 * checker models void* parameters only as opaque callback contexts, not as data buffers.
 * Otherwise a verbatim excerpt of c/btree.c: min_size and calc_key_hash (the WEAK attribute macro is
 * neutralised by the front end). Excluded: everything that builds or walks the tree (node_t
 * holds node_t* children and a value_t with a heap pointer: recursion over pointer-linked
 * structs in heap memory; free_tree / free_entry_list take T**), btree_malloc / btree_free
 * (void* allocator wrappers with no data semantics). Only //@ requires annotations are added. */
#define WEAK __attribute__((weak))

size_t min_size(size_t a, size_t b) {
    if (a < b) {
        return a;
    }

    return b;
}

//@ requires valid(key, key_len)
uint32_t WEAK calc_key_hash(uint8_t* key, size_t key_len) {
    uint32_t key_sum = 0;
    uint8_t* byte_key = (uint8_t*) key;
    for (size_t i=0; i<key_len; i++) {
        key_sum = key_sum % UINT32_MAX;
        key_sum += (byte_key[i] * (i + 1)) % UINT32_MAX;
    }

    return key_sum;
}

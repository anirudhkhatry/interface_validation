/* Verbatim excerpt of c/rhbloom.c: struct rhbloom, the key macros, rhbloom_mix,
 * rhbloom_testadd, rhbloom_test, rhbloom_memsize, rhbloom_upgraded, rhbloom_clear.
 * Excluded: rhbloom_new / rhbloom_new_with_allocator (double `p`, log/pow/round),
 * rhbloom_free (calls the free function pointer stored in the struct), rhbloom_grow /
 * rhbloom_addkey / rhbloom_add (allocate through the stored malloc function pointer and
 * re-insert into a newly allocated table: assignment of a new block into an input field).
 * Preconditions are stated in the contracts (reference/contracts.json). */
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* from <stdint.h> (includes are stripped by the front end) */
#define UINT64_C(c) c ## UL

struct rhbloom {
    // allocator
    void*(*malloc)(size_t);
    void(*free)(void*);
    
    // robinhood fields
    size_t count;       // number of keys in hashtable
    size_t nbuckets;    // number of buckets
    uint64_t *buckets;  // hashtable buckets

    // bloom fields
    size_t k;           // number of bits per key
    size_t m;           // number of bits total
    uint8_t *bits;      // bloom bits
};

// dib/key entry as a uint64
#define RHBLOOM_KEY(x) ((uint64_t)(x)<<8>>8)
#define RHBLOOM_DIB(x) (int)((uint64_t)(x)>>56)
#define RHBLOOM_SETKEYDIB(key,dib) (RHBLOOM_KEY((key))|((uint64_t)(dib)<<56))

static uint64_t rhbloom_mix(uint64_t key) {
    // https://zimbry.blogspot.com/2011/09/better-bit-mixing-improving-on.html
    // hash u64 using mix13
    key ^= key >> 30;
    key *= UINT64_C(0xbf58476d1ce4e5b9);
    key ^= key >> 27;
    key *= UINT64_C(0x94d049bb133111eb);
    key ^= key >> 31;
    return key;
}

static bool rhbloom_testadd(struct rhbloom *rhbloom, uint64_t key, bool add) {
    // We only want the 56-bit key in order to match correcly with the
    // robinhood entries, upon upgrade.
    key = RHBLOOM_KEY(key);

    // Add or check each bit
    size_t i = 0;
    size_t j = key & (rhbloom->m-1);
    while (1) {
        if (add) {
            rhbloom->bits[j>>3] |= add<<(j&7);
        } else if (!((rhbloom->bits[j>>3]>>(j&7))&1)) {
            return false;
        }
        if (i == rhbloom->k-1) {
            break;
        }
        // Pick the next bit. Use part of the mix13 forumula to help get a more
        // randomized value.
        key *= UINT64_C(0x94d049bb133111eb);
        key ^= key >> 31;
        j = key & (rhbloom->m-1);
        i++;
    }

    return true;
}

/// Check if key probably exists in filter.
/// @return true if probably exists or false if not exists
bool rhbloom_test(struct rhbloom *rhbloom, uint64_t key) {
    key = rhbloom_mix(key);
    if (rhbloom->bits) {
        return rhbloom_testadd(rhbloom, key, false);
    }
    if (!rhbloom->buckets) {
        return false;
    }
    key = RHBLOOM_KEY(key);
    int dib = 1;
    size_t i = key & (rhbloom->nbuckets-1);
    while (1) {
        bool yes = RHBLOOM_KEY(rhbloom->buckets[i]) == key;
        bool no = RHBLOOM_DIB(rhbloom->buckets[i]) < dib;
        if (yes || no) {
            return yes;
        }
        dib++;
        i = (i + 1) & (rhbloom->nbuckets-1);
    }
}

/// Get the memory size in bytes of this filter.
size_t rhbloom_memsize(struct rhbloom *rhbloom) {
    size_t size = sizeof(struct rhbloom);
    size += rhbloom->bits ? rhbloom->m >> 3 : rhbloom->nbuckets << 3;
    return size;
}

/// Returns true if been upgraded to a bloom filter
bool rhbloom_upgraded(struct rhbloom *rhbloom) {
    return !!rhbloom->bits;
}

/// Clear all entries in the filter without freeing resources.
void rhbloom_clear(struct rhbloom *rhbloom) {
    if (rhbloom->bits) {
        memset(rhbloom->bits, 0, rhbloom->m >> 3);
    } else if (rhbloom->buckets) {
        memset(rhbloom->buckets, 0, rhbloom->nbuckets << 3);
        rhbloom->count = 0;
   }
}

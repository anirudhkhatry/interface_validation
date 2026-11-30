/* Verbatim excerpt of c/rset.c (+ the rset_t typedef of c/rset.h): the read-only queries
 * (cardinality, length, contains) with their static helpers, and truncate / fill.
 * Added: INLINE / NOINLINE defined empty (the original expands them to
 * __attribute__((always_inline/noinline)), which the C parser does not accept; inlining does
 * not change the semantics). Excluded: everything that allocates or reallocates (rset_import,
 * rset_new, rset_copy, rset_grow*, rset_add*, rset_convert*), memcmp/memcpy on uint16_t
 * buffers (rset_equals, rset_copy_to), SSE intersection; see NOTES.md. */
#include <stdint.h>
#include <stdbool.h>

#define INLINE
#define NOINLINE

typedef struct {
    uint16_t *buffer;
    unsigned size;
} rset_t;

const static unsigned default_size = 8;
const static unsigned growth_factor = 2;

const static unsigned max_cardinality = 1 << 16;
const static unsigned low_cutoff = 1 << 12;
const static unsigned high_cutoff = max_cardinality - low_cutoff;
const static unsigned max_item = 0xFFFF;
const static unsigned max_size = low_cutoff;

static bool INLINE rset_is_empty(const rset_t *set)
{
    return set->buffer[0] == 2 && set->buffer[1] == max_item;
}

static bool INLINE rset_is_full(const rset_t *set)
{
    return set->buffer[0] == 0;
}

static bool INLINE rset_is_bitset(const rset_t *set)
{
    unsigned cardinality = *set->buffer;
    return cardinality > low_cutoff && cardinality <= high_cutoff;
}

static bool INLINE rset_is_array(const rset_t *set)
{
    unsigned cardinality = *set->buffer;
    return cardinality <= low_cutoff;
}

static bool INLINE rset_is_inverted_array(const rset_t *set)
{
    unsigned cardinality = *set->buffer;
    return cardinality > high_cutoff;
}

unsigned rset_cardinality(const rset_t *set)
{
    if (rset_is_full(set))
        return max_cardinality;
    if (rset_is_empty(set))
        return 0;
    return *set->buffer;
}

bool rset_truncate(rset_t *set)
{
    set->buffer[0] = 2;
    set->buffer[1] = max_item;
    return true;
}

bool rset_fill(rset_t *set)
{
    set->buffer[0] = 0;
    return true;
}

static unsigned INLINE rset_length_for(unsigned cardinality)
{
    if (!cardinality)
        cardinality = 1;
    else if (cardinality >= high_cutoff)
        cardinality = max_cardinality - cardinality;
    else if (cardinality > low_cutoff)
        cardinality = low_cutoff;
    return sizeof(uint16_t) * cardinality;
}

unsigned rset_length(const rset_t *set)
{
    return sizeof(uint16_t) + rset_length_for(rset_cardinality(set));
}

static bool INLINE rset_contains_array(const rset_t *set, uint16_t item)
{
    unsigned cardinality = *set->buffer;
    if (cardinality > high_cutoff)
        cardinality = max_cardinality - cardinality;
    uint16_t *array = set->buffer + 1;
    int first = 0, last = cardinality - 1, middle = (first + last) / 2;
    while (first <= last) {
        if (array[middle] == item)
            return true;
        if (array[middle] < item)
            first = middle + 1;
        else
            last = middle - 1;
        middle = (first + last) / 2;
    }
    return false;
}

static bool INLINE rset_contains_bitset(const rset_t *set, uint16_t item)
{
    return set->buffer[(item >> 4) + 1] & (1 << (item & 0xF));
}

bool rset_contains(const rset_t *set, uint16_t item)
{
    if (rset_is_full(set))
        return true;
    if (rset_is_empty(set))
        return false;
    if (rset_is_array(set))
        return rset_contains_array(set, item);
    if (rset_is_inverted_array(set))
        return !rset_contains_array(set, item);
    return rset_contains_bitset(set, item);
}

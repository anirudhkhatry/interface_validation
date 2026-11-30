/* Verbatim excerpt of c/bitset.h and c/bitset.c (fslib): word_t, struct _bitset, WORD_SIZE,
 * bindex, boffset and every bitset operation that neither allocates nor frees.
 * Excluded: bitset_create (malloc of the struct and of the word array, returned by pointer),
 * bitset_remove (free). The header's prototypes are omitted (`bitset_set_all();` there has no
 * parameter list). Only //@ requires annotations are added: the word array holds n_words words
 * and bit b lies inside it (b / WORD_SIZE < n_words, written as a disjunction for
 * n_words <= 3 because the annotation language has no `*` or `/`; N = 3 bounds n_words anyway),
 * and union/intersect's `assert(a->n_words == b->n_words)` (a no-op for the checker). */
#include <inttypes.h>

typedef uint32_t word_t;

struct _bitset { 
    word_t *words; 
    int n_words; 
};

enum { WORD_SIZE = sizeof(word_t) * 8 };

//@ requires b >= 0
static inline int bindex(int b) { return b / WORD_SIZE; }
//@ requires b >= 0
static inline int boffset(int b) { return b % WORD_SIZE; }

//@ requires valid(bitset, 1) && bitset->n_words >= 0 && valid(bitset->words, bitset->n_words)
//@ requires b >= 0 && ((b < 32 && bitset->n_words >= 1) || (b < 64 && bitset->n_words >= 2) || (b < 96 && bitset->n_words >= 3))
void bitset_set(struct _bitset * bitset, int b) { 
    bitset->words[bindex(b)] |= 1 << (boffset(b)); 
}

//@ requires valid(bitset, 1) && bitset->n_words >= 0 && valid(bitset->words, bitset->n_words)
//@ requires b >= 0 && ((b < 32 && bitset->n_words >= 1) || (b < 64 && bitset->n_words >= 2) || (b < 96 && bitset->n_words >= 3))
void bitset_clear(struct _bitset * bitset, int b) { 
    bitset->words[bindex(b)] &= ~(1 << (boffset(b)));
}

//@ requires valid(bitset, 1) && bitset->n_words >= 0 && valid(bitset->words, bitset->n_words)
//@ requires b >= 0 && ((b < 32 && bitset->n_words >= 1) || (b < 64 && bitset->n_words >= 2) || (b < 96 && bitset->n_words >= 3))
int bitset_get(struct _bitset * bitset, int b) { 
    return bitset->words[bindex(b)] & (1 << (boffset(b))) ? 1 : 0;
}

//@ requires valid(bitset, 1) && bitset->n_words >= 0 && valid(bitset->words, bitset->n_words)
void bitset_clear_all(struct _bitset * bitset) { 
    for(int i = 0; i < bitset->n_words; ++i)
        bitset->words[i] = 0; 
}
    
//@ requires valid(bitset, 1) && bitset->n_words >= 0 && valid(bitset->words, bitset->n_words)
void bitset_set_all(struct _bitset * bitset) {
    for(int i = 0; i < bitset->n_words; ++i)
        bitset->words[i] = ~0; 
}

//@ requires valid(a, 1) && a->n_words >= 0 && valid(a->words, a->n_words)
//@ requires valid(b, 1) && b->n_words == a->n_words && valid(b->words, b->n_words)
void bitset_union(struct _bitset * a, const struct _bitset * b) {
    assert ( a->n_words == b->n_words ); 

    for(int i = 0; i < a->n_words; ++i)
        a->words[i] |= b->words[i]; 
}

//@ requires valid(a, 1) && a->n_words >= 0 && valid(a->words, a->n_words)
//@ requires valid(b, 1) && b->n_words == a->n_words && valid(b->words, b->n_words)
void bitset_intersect(struct _bitset * a, const struct _bitset * b) {
    assert ( a->n_words == b->n_words ); 

    for(int i = 0; i < a->n_words; ++i)
        a->words[i] &= b->words[i]; 
}

//@ requires valid(bitset, 1) && bitset->n_words >= 0 && valid(bitset->words, bitset->n_words)
struct _bitset * bitset_toggle_all(struct _bitset * bitset) {
    for(int i = 0; i < bitset->n_words; ++i)
        bitset->words[i] ^= ~0; 
    return bitset;
}

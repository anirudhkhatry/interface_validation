/* Verbatim excerpt of c/closed_syncmers.h: base_to_bits, complement_base. Excluded:
 * add_minimizer, compute_closed_syncmers, compute_closed_syncmers_naive (MinimizerResult holds an
 * unsigned __int128 field; NUL-terminated sequence string; fprintf; see NOTES). */
#include <stdint.h>

// Convert nucleotide base to 2-bit representation
static inline uint8_t base_to_bits(char base) {
    switch(base) {
        case 'A': case 'a': return 0;
        case 'C': case 'c': return 1;
        case 'G': case 'g': return 2;
        case 'T': case 't': return 3;
        default: return 0; // Treat unknown as 'A'
    }
}

// Get complement base in 2-bit encoding
static inline uint8_t complement_base(uint8_t base) {
    return 3 - base; // Complement: A<->T, C<->G
}

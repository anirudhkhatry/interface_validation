/* Verbatim excerpt of c/fnv.c / c/fnv.h: the FNV-1 hash (fnv1) and the macros it uses.
 * Excluded: getDigest (sprintf into a string, union fnvhash), print_bin (static char buffer,
 * returns a string), and all of fleur.c (BloomFilter/header contain a `double p`; FILE* I/O;
 * fleur_fingerprint takes a uint64_t ** out-parameter; fleur_initialize uses log/pow/ceil).
 * Only //@ requires annotations are added. */
#define FNV_PRIME ((uint64_t)1099511628211)
#define FNV_OFFSET ((uint64_t)14695981039346656037UL)

//@ requires valid(buf, buf_size)
uint64_t fnv1(char *buf, size_t buf_size) {
   uint64_t h = FNV_OFFSET;
   for (size_t i = 0; i < buf_size; i++) {
      h *= FNV_PRIME;
      h ^= buf[i];
   }
   return h;
}

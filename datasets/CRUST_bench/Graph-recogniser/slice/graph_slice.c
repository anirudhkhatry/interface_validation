/* Verbatim excerpt of c/hash.h (Graph-recogniser): hash_t, the integer constants and rehash.
 * Excluded: o_key_t / o_data_t (const char *), hash_by_power, hash, alternative_hash
 * (NUL-terminated string scan), compare_keys (strcmp); see NOTES.md. Nothing is changed. */
typedef unsigned hash_t;

static const hash_t power = 131;
static const hash_t alternative_power = 171;
static const hash_t rehasher = 718841;

static inline hash_t rehash(hash_t h) {
	return h + rehasher;
}

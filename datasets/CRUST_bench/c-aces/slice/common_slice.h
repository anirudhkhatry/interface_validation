/* Verbatim excerpt of c/src/include/Common.h (struct types and the static inline helpers).
 * Only //@ requires annotations are added. */
typedef struct {
  uint64_t gcd;
  int64_t a;
  int64_t b;
} Xgcd;

typedef struct {
  uint64_t first;
  uint64_t second;
} Pair;

static inline uint64_t max(uint64_t a, uint64_t b) { return a > b ? a : b; }

static inline uint64_t min(uint64_t a, uint64_t b) { return a < b ? a : b; }

static inline uint64_t clamp(uint64_t min_value, uint64_t max_value,
                             uint64_t value) {
  return max(min_value, min(max_value, value));
}

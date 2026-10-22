#include <stddef.h>

// Returns 1 if found; otherwise returns 0 and leaves *pos unchanged.
//@ requires valid(a, n)
//@ requires valid(pos, 1)
int find_first(const int *a, size_t n, int target, size_t *pos) {
    for (size_t i = 0; i < n; ++i) {
        if (a[i] == target) {
            *pos = i;
            return 1;
        }
    }
    return 0;
}

#include <stddef.h>

// Returns the index of the last occurrence of target, or -1.
//@ requires valid(a, n)
long find_last(const int *a, size_t n, int target) {
    long r = -1;
    for (size_t i = 0; i < n; i++) {
        if (a[i] == target) {
            r = (long)i;
        }
    }
    return r;
}

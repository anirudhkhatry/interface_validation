#include <stddef.h>

//@ requires valid(a, n)
size_t count_less(const int *a, size_t n, int t) {
    size_t c = 0;
    for (size_t i = 0; i < n; i++) {
        if (a[i] < t) {
            c++;
        }
    }
    return c;
}

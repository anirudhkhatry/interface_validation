#include <stddef.h>

//@ requires valid(a, n)
long sum(const int *a, size_t n) {
    long s = 0;
    for (size_t i = 0; i < n; i++) {
        s += a[i];
    }
    return s;
}

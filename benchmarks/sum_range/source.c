#include <stddef.h>

//@ requires valid(a, n)
//@ requires lo <= hi && hi <= n
long sum_range(const int *a, size_t n, size_t lo, size_t hi) {
    long s = 0;
    for (size_t i = lo; i < hi; i++) {
        s += a[i];
    }
    return s;
}

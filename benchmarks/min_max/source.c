#include <stddef.h>

//@ requires valid(a, n) && n >= 1
//@ requires valid(mn, 1) && valid(mx, 1)
void min_max(const int *a, size_t n, int *mn, int *mx) {
    int lo = a[0], hi = a[0];
    for (size_t i = 1; i < n; i++) {
        if (a[i] < lo) lo = a[i];
        if (a[i] > hi) hi = a[i];
    }
    *mn = lo;
    *mx = hi;
}

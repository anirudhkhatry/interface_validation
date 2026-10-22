#include <stddef.h>

//@ requires valid(a, n)
void scale(unsigned *a, size_t n, unsigned k) {
    for (size_t i = 0; i < n; i++) {
        a[i] *= k;
    }
}

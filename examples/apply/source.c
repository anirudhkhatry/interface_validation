#include <stddef.h>

//@ requires valid(a, n)
void apply(int *a, size_t n,
           int (*f)(int, void *), void *ctx) {
    for (size_t i = 0; i < n; ++i) {
        a[i] = f(a[i], ctx);
    }
}

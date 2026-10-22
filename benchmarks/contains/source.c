#include <stddef.h>

//@ requires valid(a, n)
int contains(const int *a, size_t n, int t) {
    for (size_t i = 0; i < n; i++) {
        if (a[i] == t) {
            return 1;
        }
    }
    return 0;
}

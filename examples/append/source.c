#include <stddef.h>

// Precondition: *len < cap; a has storage for cap integers.
//@ requires valid(len, 1)
//@ requires *len < cap
//@ requires storage(a, cap)
void append(int *a, size_t *len, size_t cap, int value) {
    a[*len] = value;
    ++*len;
}

#include <stddef.h>

// Returns 1 and stores the removed element in *out, or 0 if the buffer is empty.
//@ requires valid(len, 1) && valid(out, 1)
//@ requires valid(a, *len)
int pop_back(int *a, size_t *len, int *out) {
    if (*len == 0) {
        return 0;
    }
    --*len;
    *out = a[*len];
    return 1;
}

#include <stddef.h>

// Returns 0 and stores the digit value on success; returns -1 otherwise.
//@ requires valid(out, 1)
int to_digit(unsigned char c, int *out) {
    if (c >= '0' && c <= '9') {
        *out = c - '0';
        return 0;
    }
    return -1;
}

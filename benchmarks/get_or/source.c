#include <stddef.h>

//@ requires p == NULL || valid(p, 1)
int get_or(const int *p, int dflt) {
    return p != NULL ? *p : dflt;
}

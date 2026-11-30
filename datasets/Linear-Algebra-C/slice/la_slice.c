/* Verbatim excerpt of c/utils.c: exclusiveOr. Everything else in the project works on
 * double (matrix / vector data, roundn), prints, or walks the call stack (assert,
 * printCallStack: backtrace, char**, exit). */
#include <stdbool.h>

// Basic XOR operator
bool exclusiveOr(bool a, bool b){
    return (a || b) && (!(a && b));
}

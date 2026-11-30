/* nand.c functions nand..half_sub verbatim (sub_bit, add_u4, sub_u4 need &local: see NOTES). */
#include <stdio.h>
#include <stdbool.h>
static bool nand(bool a, bool b) {
    return !(a && b);
}
static bool not(bool a) {
    return nand(a, true);
}
static bool or(bool a, bool b) {
    return 
        nand(
           not(a),
           not(b)
        );
}
static bool and(bool a, bool b) {
    return 
        not(
            nand(a, b)
        );
}
static bool xor(bool a, bool b) {
    return 
        or(
           and(a     , not(b)),
           and(not(a), b     )
        );
}
static bool add_bit(bool a, bool b, bool carry, bool* carry_result) {
    *carry_result = and(
                        or(a, b),
                        or(
                           and(a, b),
                           carry
                        )
                    );
    return xor(xor(a, b), carry);
}
static bool half_sub(bool a, bool b, bool* carry_result) {
    *carry_result = and(not(a), b);
    return xor(a, b);
}

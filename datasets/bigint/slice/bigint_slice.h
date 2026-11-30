/* Verbatim excerpt of c/bigint.h (a header-only library): the bigint struct and the functions
 * that need neither strings, realloc, I/O nor bigint_add/bigint_sub (which realloc).
 * Excluded: bigint_from_string (strlen), bigint_print (printf of digits), bigint_add, bigint_sub
 * and everything that calls them (realloc), bigint_mul/divmod/div/mod/pow/fast_pow/modinv/sqrt/
 * is_prime/inc/dec (realloc via add/sub, from_string("1") string literals), bigint_delete
 * (no observable effect besides free).
 * Only //@ requires annotations are added; `requires` keep digits in 0..9 (the type's invariant,
 * written as "the counts of the digits 0..9 add up to size") and size >= 1. */
typedef struct {
    bool is_negative;
    int64_t *digits;
    size_t size;
} bigint;

bigint bigint_zero() {
    bigint result;
    result.is_negative = false;
    result.size = 1;
    result.digits = malloc(sizeof(int64_t));
    result.digits[0] = 0;
    return result;
}

//@ requires n.is_negative <= 1 && n.size >= 1 && valid(n.digits, n.size)
bool bigint_is_64_bit(bigint n) {
    if (n.is_negative) {
        if (n.size > 10) {
            return false;
        }
        if (n.size < 10) {
            return true;
        }
    } else {
        if (n.size > 10) {
            return false;
        }
        if (n.size < 10) {
            return true;
        }
    }
    return false;
}

//@ requires valid(n, 1) && n->is_negative <= 1 && n->size >= 1 && valid(n->digits, n->size)
void bigint_remove_leading_zeros(bigint *n) {
    size_t leading_zeros = 0;
    for (size_t i = 0; i < n->size; i++) {
        if (n->digits[i] == 0) {
            leading_zeros++;
        } else {
            break;
        }
    }

    // If there are leading zeros, memmove the digits
    if (leading_zeros > 0) {
        if (leading_zeros >= n->size) {
            n->size = 1;
            n->digits[0] = 0;
            return;
        }
        n->size -= leading_zeros;
        memmove(n->digits, n->digits + leading_zeros, n->size * sizeof(int64_t));
    }
}

//@ requires n >= -9223372036854775807
bigint bigint_from_int(int64_t n) {
    bigint result;
    if (n < 0) {
        result.is_negative = true;
        n = -n;
    } else {
        result.is_negative = false;
    }
    result.size = 1;
    int64_t m = n;
    while (m > 0) {
        m /= 10;
        result.size++;
    }
    result.digits = malloc(result.size * sizeof(int64_t));
    m = n;
    for (size_t i = 0; i < result.size; i++) {
        result.digits[result.size - i - 1] = m % 10;
        m /= 10;
    }
    bigint_remove_leading_zeros(&result);
    return result;
}

//@ requires n.is_negative <= 1 && n.size >= 1 && n.size <= 18 && valid(n.digits, n.size)
int64_t bigint_to_int(bigint n) {
    int64_t result = 0;
    for (size_t i = 0; i < n.size; i++) {
        result *= 10;
        result += n.digits[i];
    }
    if (n.is_negative) {
        result = -result;
    }
    return result;
}

//@ requires n.is_negative <= 1 && n.size >= 1 && valid(n.digits, n.size)
bigint bigint_copy(bigint n) {
    bigint result;
    result.is_negative = n.is_negative;
    result.size = n.size;
    result.digits = malloc(result.size * sizeof(int64_t));
    memcpy(result.digits, n.digits, result.size * sizeof(int64_t));
    return result;
}

//@ requires a.is_negative <= 1 && a.size >= 1 && valid(a.digits, a.size) && b.is_negative <= 1 && b.size >= 1 && valid(b.digits, b.size)
bool bigint_gt(bigint a, bigint b) {
    bigint_remove_leading_zeros(&a);
    bigint_remove_leading_zeros(&b);
    if (a.size > b.size) {
        return !a.is_negative;
    }
    if (a.size < b.size) {
        return a.is_negative;
    }
    for (size_t i = 0; i < a.size; i++) {
        if (a.digits[i] > b.digits[i]) {
            return !a.is_negative;
        }
        if (a.digits[i] < b.digits[i]) {
            return a.is_negative;
        }
    }
    return false;
}

//@ requires a.is_negative <= 1 && a.size >= 1 && valid(a.digits, a.size) && b.is_negative <= 1 && b.size >= 1 && valid(b.digits, b.size)
bool bigint_eq(bigint a, bigint b) {
    bigint_remove_leading_zeros(&a);
    bigint_remove_leading_zeros(&b);
    if (a.size != b.size) {
        return false;
    }
    if (a.is_negative != b.is_negative) {
        return false;
    }
    for (size_t i = 0; i < a.size; i++) {
        if (a.digits[i] != b.digits[i]) {
            return false;
        }
    }
    return true;
}

//@ requires n.is_negative <= 1 && n.size >= 1 && valid(n.digits, n.size)
bool bigint_eqzero(bigint n) {
    bigint_remove_leading_zeros(&n);
    if (n.size == 1 && n.digits[0] == 0) {
        return true;
    }
    return false;
}

//@ requires n.is_negative <= 1 && n.size >= 1 && valid(n.digits, n.size)
bool bigint_ltzero(bigint n) {
    bigint_remove_leading_zeros(&n);
    if (n.size == 1 && n.digits[0] == 0) {
        return false;
    }
    return n.is_negative;
}

//@ requires n.is_negative <= 1 && n.size >= 1 && valid(n.digits, n.size)
bool bigint_gtzero(bigint n) {
    bigint_remove_leading_zeros(&n);
    if (n.size == 1 && n.digits[0] == 0) {
        return false;
    }
    return !n.is_negative;
}

//@ requires n.is_negative <= 1 && n.size >= 1 && valid(n.digits, n.size)
bool bigint_lezero(bigint n) {
    bigint_remove_leading_zeros(&n);
    if (n.size == 1 && n.digits[0] == 0) {
        return true;
    }
    return n.is_negative;
}

//@ requires n.is_negative <= 1 && n.size >= 1 && valid(n.digits, n.size)
bool bigint_gezero(bigint n) {
    bigint_remove_leading_zeros(&n);
    if (n.size == 1 && n.digits[0] == 0) {
        return true;
    }
    return !n.is_negative;
}

//@ requires n.is_negative <= 1 && n.size >= 1 && valid(n.digits, n.size)
bigint bigint_abs(bigint n) {
    n.is_negative = false;
    return n;
}

//@ requires a.is_negative <= 1 && a.size >= 1 && valid(a.digits, a.size) && b.is_negative <= 1 && b.size >= 1 && valid(b.digits, b.size)
bool bigint_ge(bigint a, bigint b) {
    return bigint_gt(a, b) || bigint_eq(a, b);
}

//@ requires a.is_negative <= 1 && a.size >= 1 && valid(a.digits, a.size) && b.is_negative <= 1 && b.size >= 1 && valid(b.digits, b.size)
bool bigint_lt(bigint a, bigint b) {
    return !bigint_ge(a, b);
}

//@ requires a.is_negative <= 1 && a.size >= 1 && valid(a.digits, a.size) && b.is_negative <= 1 && b.size >= 1 && valid(b.digits, b.size)
bool bigint_le(bigint a, bigint b) {
    return !bigint_gt(a, b);
}

//@ requires n.is_negative <= 1 && n.size >= 1 && valid(n.digits, n.size)
bool bigint_is_even(bigint n) {
    return n.digits[n.size - 1] % 2 == 0;
}

//@ requires n.is_negative <= 1 && n.size >= 1 && valid(n.digits, n.size)
bool bigint_is_odd(bigint n) {
    return n.digits[n.size - 1] % 2 == 1;
}


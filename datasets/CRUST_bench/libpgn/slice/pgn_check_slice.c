/* Verbatim excerpt of c/check.h and c/check.c: pgn_check_t, __pgn_check_from_string,
 * pgn_check_from_string. Only //@ requires annotations are added: the original scans a
 * NUL-terminated string; here 3 readable bytes, and not three leading '+' (the C asserts
 * check <= 2, and the tool treats assert as a no-op, so the domain excludes it). */
#include <stddef.h>

typedef enum pgn_check_t {
    PGN_CHECK_MATE = -1,
    PGN_CHECK_NONE = 0,
    PGN_CHECK_SINGLE,
    PGN_CHECK_DOUBLE,
} pgn_check_t;

//@ requires valid(str, 3) && (str[0] != 43 || str[1] != 43 || str[2] != 43) && valid(consumed, 1) && *consumed < 1000000
pgn_check_t __pgn_check_from_string(char *str, size_t *consumed)
{
    size_t cursor = 0;
    pgn_check_t check = PGN_CHECK_NONE;

    switch (str[cursor]) {
        case '+':
            while (str[cursor] == '+') {
                check++;
                cursor++;
            }

            assert(check <= 2);
            break;

        case '#':
            check = PGN_CHECK_MATE;
            cursor++;
            break;
    }

    *consumed += cursor;
    return check;
}

//@ requires valid(str, 3) && (str[0] != 43 || str[1] != 43 || str[2] != 43)
pgn_check_t pgn_check_from_string(char *str)
{
    size_t consumed = 0;
    return __pgn_check_from_string(str, &consumed);
}

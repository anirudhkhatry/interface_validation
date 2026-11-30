/* wave 3 (CBMC) addition; not part of CRUST-bench's C.
 * 1. ft_printf.c calls write(2) without including <unistd.h> (an implicit declaration, invalid
 *    since C99). CBMC then binds the call to its library model without passing the arguments,
 *    so the prototype is supplied here (cfront drops #include lines; CBMC sees it).
 * 2. Read only by the checker's C front end (cfront), never by CBMC: cfront parses every
 *    function body with pycparser, which cannot parse `va_arg(ap, int)` (a type as a macro
 *    argument). `format` and `ft_printf` are not selected for checking; these macros only let
 *    the file be parsed. CBMC (which defines __CPROVER__) uses the real <stdarg.h>.
 * 3. Environment assumption (migration.json "assumptions"), CBMC only: write(2) to fd 1 succeeds
 *    and writes all n bytes. CBMC's own model of write returns an arbitrary result, which makes
 *    every function's result a function of the (unmodelled) environment: checks B and D-cut then
 *    refute every contract (see NOTES.md, "CBMC back end (wave 3)"). */
#include <unistd.h>
#ifndef __CPROVER__
# define va_arg(ap, T) (*(T *)(ap))
# define va_start(ap, last) ((void)0)
# define va_end(ap) ((void)0)
#endif
#ifdef __CPROVER__
ssize_t write(int fd, const void *buf, size_t n)
{
    (void)fd; (void)buf;
    return (ssize_t)n;
}
#endif

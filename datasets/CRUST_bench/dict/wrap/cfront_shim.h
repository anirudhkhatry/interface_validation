/* Front-end shim (not part of dict). The checker's declaration front end (cfront) parses the
 * sources without their #include lines and has no <stdarg.h> macros, so `va_arg(ap, void *)` is a
 * syntax error there and the whole file is rejected. These definitions exist only for that parse
 * (they make the variadic helpers parse; cfront then skips them as unsupported). CBMC defines
 * __CPROVER__, so the harness sees none of this and compiles the real dict.c with <stdarg.h>. */
#ifndef __CPROVER__
typedef int wchar_t;               /* <wchar.h> */
#define va_start(ap, last) ((void)0)
#define va_end(ap) ((void)0)
#define va_arg(ap, T) (*(T *)(ap))
#endif

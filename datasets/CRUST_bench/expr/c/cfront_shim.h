/* For the cfront declaration pass only. cfront preprocesses with -U__GNUC__, which selects
   mapper_expr.c's non-GNU `static void trace(...)` (not C99; pycparser rejects it). gcc, goto-cc and
   cbmc define __GNUC__ themselves, so for them this file is empty and the macros are used, as in
   every real build. */
#ifndef __GNUC__
#define __GNUC__ 4
#endif

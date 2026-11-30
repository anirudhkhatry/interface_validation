/* Front-end shim (not part of blt). The checker's declaration front end (cfront) reads the sources
 * with their #include lines blanked, and resolves a pointer typedef to a struct that is not yet
 * defined *at its first use* -- cbt.h's prototypes use the opaque handles `cbt_t` / `cbt_it`
 * before cbt.c defines `struct cbt_s` / `struct cbt_leaf_s`, so every field access through them
 * failed to type-check ("field access on a non-struct"). Worse, `struct cbt_s` itself has callback fields taking a
 * `cbt_t`, so the typedef is first resolved inside the struct's own definition, as `void *`. For
 * cfront only, the two handles are therefore macros for the struct pointer types (cbt.h is not
 * listed; cbt.c's definitions then precede every use). CBMC
 * defines __CPROVER__ and sees none of this: the harness compiles cbt.c, which includes cbt.h. */
#ifndef __CPROVER__
#define cbt_t struct cbt_s *
#define cbt_it struct cbt_leaf_s *
#endif

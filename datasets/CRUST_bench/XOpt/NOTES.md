# XOpt (CRUST-bench) — command-line option parser + portable snprintf

Source: `CBench/XOpt/{xopt.c,xopt.h,snprintf.c}` (copied to `c/`); prescribed interface:
`RBench/XOpt/src/interfaces/{xopt.rs,snprintf.rs}` (copied to `rust_interface/`). ~30 C functions.

## Slice (`slice/xopt_slice.c`, verbatim)
`getnumsep` (number of thousands separators for a digit count), in the original build configuration
(`HAVE_LOCALECONV` undefined, so the `localeconv()` branch is preprocessed away).

## Excluded
| C function(s) | blocking constructs |
|---|---|
| `rpl_vsnprintf`, `rpl_snprintf`, `rpl_vasprintf`, `rpl_asprintf` | variadic / `va_list`, format strings, `char **` |
| `fmtstr`, `fmtint`, `printsep` | write into a `char *` buffer via `OUTCHAR`; Rust `&mut String` |
| `fmtflt`, `getexponent`, `cast`, `myround`, `mypow10` | `long double` / `f64` |
| `convert` | indexes a string literal (`"0123456789abcdef"`); Rust `buf: &mut String` |
| `mymemcpy` | `void *` copies (compiled out) |
| `xopt_context`, `xopt_parse`, `xopt_autohelp`, `_xopt_*` | strings, `const char **argv`, `FILE *`, variadic `_xopt_set_err`, `void *data` with offsets |

## Prescribed interface
`fn getnumsep(digits: i32) -> i32` — identity.

## Reference contracts (N = 2)
5 obligations, all valid; `getnumsep` **certified**. No precondition needed: the only overflow candidate,
`digits - 1` for `digits = INT_MIN`, is not reached because `INT_MIN % 3 != 0`.

## Faults
| fault | verdict |
|---|---|
| `digits` declared `u32` | rejected by A (prescribed signature) |
| `digits` passed through `i8` | rejected by B (natively confirmed) |
| result counts groups (`Return + 1`) | **accepted** (information-preserving) |

## Findings
* Prescribed interface adequate for `getnumsep`. Several RBench signatures drop C information: `convert(value,
  buf: &mut String, base, caps)` has no return value (C returns the number of digits written, unterminated and in
  reverse order) and no `size` bound; `fmtint(..., value: i32, ...)` narrows C's `INTMAX_T` (64-bit) value.
* Tool gaps: strings / `char` buffers mapped to `String`, floats, variadic functions (≈ 29 functions).

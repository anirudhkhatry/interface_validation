# skp (CRUST-bench) — code-point classifiers of a PEG-style scanner

Source: `CBench/skp/src/skp.h` (single-header library, ~70 function definitions: scanner `skp_`,
pattern matcher `match`, AST builder `ast_*`), `skp.c` (only `#include "skp.h"`).
Prescribed interface: `RBench/skp/src/interfaces/skp.rs`.

## Slice (`slice/skp_slice.h`, verbatim lines 168–356 of `c/skp.h`)
`chr_cmp`, `is_blank`, `is_break`, `is_space` (calls `is_blank`, `is_break`), `is_digit`,
`is_xdigit`, `is_upper`, `is_lower`, `is_alpha`, `is_idchr`, `is_alnum` (calls `is_alpha`,
`is_digit`), `is_ctrl`, `get_close`, `get_qclose` — 14 functions. Only change: the debug macro
`_skptrace(...)` is defined empty (as in a non-DEBUG build). No data-flow edges (callees receive
the caller's parameter, not a call result).

## Excluded
* `skp_`, `match`, `skp_next`, `is_oneof`, `is_string`, `skp_loop_len`: NUL-terminated `char *`
  scanning with `char **` out-parameters (pointers to pointers), Rust side `&str` / `(u32, &str)`.
* `ast_*`, `skp_parse`, `skp_memoize`, ...: `ast_t` holds run-time `char *` pointers, arrays of
  nodes reallocated with `realloc`, `jmp_buf` / `longjmp`; Rust side `Ast` with `String` / `Vec`.
* `skptrace`, `astprint*`: I/O, variadic. `skp_zero`: mutable (volatile) global.

## Prescribed interface
Used as is: `fn is_X(c: u32) -> bool`, `fn chr_cmp(a: u32, b: u32, fold: i32) -> bool`,
`fn get_close(open: u32) -> u32`, `fn get_qclose(open: u32) -> u32`.

## Idioms
C `int` truth value → Rust `bool` (`beta = Return != 0`); `uint32_t` "code point" that is really
the UTF-8 byte sequence packed big-endian (`0xC2A0` for U+00A0), kept as `u32`.

## Reference contracts (N = 2)
74 obligations: 70 valid, 4 **unsupported** (`chr_cmp`: `call to unknown function tolower`).
13 functions **certified** (loop-free, scalar), `chr_cmp` inconclusive.

## Faults
| fault | verdict |
|---|---|
| `is_ctrl`: polarity inverted (`Return == 0`) | accepted (intent gap, information-preserving) |
| `is_blank`: code point truncated to its low byte | rejected by B (`c = 9` vs `c = 0xC209`), natively confirmed |
| `is_break`: code point truncated to 16 bits | rejected by B (`13` vs `0x1000D`), natively confirmed |
| `get_close`: `fn get_close(open: u8) -> u8` | rejected by A (prescribed signature) |

## Findings
* Prescribed interface adequate for the slice.
* **C bugs (not reported by the tool, which takes the C as the specification; confirmed natively
  with gcc):** in `is_blank`, `case 0x00E38080:` can never match `c & 0xFFFFFF00` (low byte is not
  zero), so U+3000 (`0xE38080`) is never blank; and the `case 0x00000000: return c == 0xA0` arm is
  dead because every `c < 0xFF` returns earlier, so ISO-8859 NBSP `0xA0` is never blank. Outside
  the slice, `skp_next` does `c = *s++` on a plain (signed) `char`, so a UTF-8 lead byte such as
  `0xC2` becomes `0xFFFFFFC2` and multi-byte code points never equal the packed constants the
  classifiers test (`0xC2A0`, `0xE280A8`, ...).
* Tool gap: libc `tolower` (ctype) not modelled (1 function).

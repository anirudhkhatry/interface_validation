# tisp (CRUST-bench) — tiny lisp interpreter: integer / character helpers

Source: CBench/tisp/tisp.c, tisp.h, tib/{core,string,io,os,math}.c (~95 functions); prescribed
interface: RBench/tisp/src/interfaces/{tisp,core,io,math,os,string}.rs.

## Slice (`slice/tisp_slice.c`, verbatim + `//@ requires`)
`frac_reduce` (Euclid's gcd on `abs` values, writes back through `int *num, *den`), `esc_char`
(escape-letter switch). 2 functions; no calls between them.

## Excluded
* Everything on `Val` / `Rec` / `Tsp`: `struct Val` is a tagged **union** with `double num, den`,
  `char *` strings, function pointers and nested `Val`/`Rec` pointers; `Rec` holds `struct Entry *items`
  with `char *key`; `Tsp` holds the reader's `char *file`, `void **libh`. Covers `mk_*`, `rec_*`,
  `tsp_lstlen`, `vals_eq`, the reader (`read_*`, `skip_ws`, `tisp_read*`), the evaluator, and every
  `prim_*` / `form_*` of `tib/` (Rust: `Option<Val>`, enums `TspType`, `ValUnion`).
* `is_sym`, `is_op` (`strchr` on string literals), `isnum`, `hash` (NUL-terminated `char *`),
  `esc_str` (malloc'd string), `count_parens` (`char *` + NUL test; Rust `&str`), `read_file` (I/O),
  `tsp_type_str` (string literals), `math.c` (doubles, `pow`, `fmod`).

## Prescribed interface (normalisation)
`frac_reduce(num: &mut i32, den: &mut i32)` verbatim. `esc_char(c: char) -> char`: Rust `char` is not in
the DSL; normalised to `u8` (`alpha = c as u8`, `beta = Return as u8`): the C `char` is one byte.

## Idioms
`int *` in/out parameters -> `&mut i32`; gcd loop with `%`; character escapes in a `switch` with
fall-through to `default`.

## Reference contracts (N = 2)
8 obligations: 6 valid, 2 counterexamples (structural). `frac_reduce` **validated**;
`esc_char` falsified **by a front-end bug**: check A "contract can be evaluated" fails with
`ord() expected a character, but string of length 2 found` — the character-constant parser
(`cfront._parse_int_const`) knows `'\n' '\t' '\0' '\\' '\''` but not `'\r'` (used in `case 'r': return '\r';`).
No C execution is involved.
With N = 4, `frac_reduce`'s D check (and B under a fault) timed out (32-bit `%` / `/` in a loop);
N = 2 decides everything in ~60 s.
Domain: `*den != 0` (division by zero), `*num`, `*den != INT_MIN` (`abs(INT_MIN)` is UB).

## Faults (`frac_reduce`)
| fault | result |
|---|---|
| denominator not passed (`alpha.den = 1`) | rejected by B (natively confirmed) |
| reduced denominator from `Pre` | rejected by A (beta_post must describe the post-state) |
| `num` / `den` swapped in the post-state | rejected by A (structural: `beta_post.num` must describe `num`) |

## Findings
* Prescribed interface adequate for the slice; across the project the RBench types replace the C tagged
  union with Rust enums (`ValUnion`), `Option<Val>` for NULL results, and `&str` for `char *`.
* `mk_rat(num: i32, den: i32) -> Option<Val>` vs C `mk_rat(int, int)` returning `Val` (NULL on error):
  consistent.
* Tool gaps: unions / tagged values (most of the project), floating point (`math.c`, ratio values),
  strings, the `'\r'` character constant (front-end bug), and slow 32-bit division in loops (N had to be 2).

# lambda-calculus-eval (CRUST-bench) — token classification

Source: `c/parser.c` (19 functions; the project has ~49 in src/ and hash-table/); prescribed
interface: `rust_interface/parser.rs` (and the other modules).

## Slice (`slice/parser_slice.c`, verbatim, with the `tokens_t` enum of `common.h`)
`parse_token` (calls `is_variable`), `is_variable`, `is_uppercase`. 3 functions, no data-flow
edges (the call result is only tested).

## Excluded
* Everything reading `FILE *` streams (`peek`, `next`, `consume`, `parse_*`), AST construction
  and printing (`AstNode` is a tagged union of pointers to malloc'd structs holding `char *`;
  Rust: enum `AstNodeUnion` with `String` fields), the string-keyed hash table (`hash` over a
  NUL-terminated key, linked buckets; Rust `HashMap<String, AstNode>`), `alpha_convert` (mutable
  global `n`, `sprintf`), `config.c` (strings, files), typechecker and reducer (trees, strings),
  `common.c` (varargs `format`, `print_verbose`; string buffers).

## Prescribed interface (normalisation)
* Rust `char` (no DSL type) is written `u32` (its scalar value); a C `char` byte `b` becomes
  `b as u8 as char`, i.e. `alpha.token = (token as u8) as u32`.
* `parse_token -> common::tokens_t`: a fieldless Rust enum declared in the same order as the C
  enum, written as its discriminant `i32` (`t as i32` equals the C value), `beta_ret = Return`.
* C `bool` → `bool` (`Return != 0`).

## Reference contracts (N = 2, 1 s)
16 obligations, all valid; all 3 functions **certified** (loop-free).

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| `parse_token`: enum translation forgets `ERROR` and defaults to `L_PAREN` | rejected by D (natively confirmed) |
| `parse_token`: discriminants shifted by one | **accepted** (information-preserving) |
| `is_variable`: char sign-extended (`token as u32`: bytes >= 0x80 become invalid scalar values) | **accepted**: still injective; the DSL cannot express that a `char` must be a valid Unicode scalar value |
| `is_uppercase`: polarity inverted | **accepted** (intent gap) |

## Findings
* Prescribed interface adequate for the slice (C `char` → Rust `char` is a widening; Rust enum
  order matches C).
* DSL gaps: no `char` type (validity of scalar values), no Rust enums (written as discriminants).
* Tool gaps for the rest: `FILE *` I/O, unions, strings, mutable globals, varargs.

# jccc (CRUST-bench) — toy C compiler; two character classifiers in scope

Source: CBench/jccc/src (lexer, parser, x86/RISC-V codegen, list, hashmap, test drivers; the relevant files copied
to `c/`); prescribed interface: RBench/jccc/src/interfaces/*.rs (`rust_interface/`).

## Slice (`slice/jccc_slice.c`, verbatim, no annotations)
`starts_operator`, `ttype_one_char` (+ the `TokenType` enum from `token.h`) — 2 of ~70 C function definitions.
No edges.

## Excluded
| C | blocking construct |
|---|---|
| `lex`, `real_lex`, `unlex`, `skip_to_token`, `lexer_getchar`, `lexer_ungetchar` | `FILE*` I/O (`getc`/`ungetc`), `Lexer` with inline `char[256]` arrays and an array of 5 `Token` structs |
| `in_string`, `valid_operator_sequence`, `ttype_many_chars`, `ttype_from_string` | NUL-terminated strings, `strcmp`, global `char* operator_strings[]` (pointer array, string literals) |
| `ttype_name` | global table of string literals; returns `const char*` (RBench `String`) |
| `is_valid_numeric_or_id_char` | `isalnum` (libc, no model) |
| codegen (`start_main`, `end_main*`, `start_func`, `end_func`, `init_int_literal`, `op_on_rax_with_rdi`, `code_gen_init`, RISC-V) | `static char[]` buffers, `sprintf`/`strcat`, mutable global `GEN_STATE`; RBench returns `String` |
| `ttype_to_op` | in subset, but **no RBench counterpart** (and RBench `enum Op {}` is empty) |
| parser (`parse*`, `make_cst`) | file I/O, `Lexer`, CST structs with pointers to pointers |
| list (`create_list` ... `literate`) | `void **` (pointer to pointer) array fields, linked blocks, `void*` elements; RBench `Box<dyn Any>` |
| hashmap | `char*` keys, `strcmp`, `struct BucketNode **`, function-pointer fields over strings |
| `test_*`, `main`, `testing_*` | test drivers, `printf`, `argv` |

## Prescribed interface (normalised)
* `fn starts_operator(c: char) -> i32` is written `fn starts_operator(c: u8) -> i32`: the DSL has no `char`; a C `char`
  becomes the code point `c as u8` (Latin-1 reading of the byte, injective), which is what `c as u8 as char` gives.
* `fn ttype_one_char(c: char) -> TokenType` is written `-> u32`: Rust enums are not in the DSL; RBench's `TokenType`
  lists the 85 variants in exactly the C order (checked by reading), so the Rust value is identified by its
  discriminant `Return as u32`.

## Idioms
`char` -> `char` (code point), `switch` classifier returning an `int` flag / a C enum.

## Reference contracts (N = 2)
10 obligations: 6 valid, **4 unsupported**. `starts_operator` **certified**; `ttype_one_char` **inconclusive**
(`unsupported: call to unknown function isdigit` in its `default:` branch).

## Faults (`reference/faults.json`, on `starts_operator`)
| fault | verdict |
|---|---|
| returns `bool` instead of the prescribed `i32` | rejected by A (prescribed signature) |
| flag polarity inverted | **accepted** (information-preserving; intent gap) |
| lossy char conversion (`'='` becomes NUL) | rejected by B (natively confirmed: `'='` -> 1, NUL -> 0) |

## Findings
* Interface remarks: RBench `enum Op {}` has **no variants**, so the prescribed `op_on_rax_with_rdi(op: Op)` cannot be
  called at all (C has `OP_ADD, OP_SUB, OP_MOV, OP_NOP`). RBench keeps C's `int` flags (`starts_operator -> i32`,
  `in_string -> i32`) instead of `bool`. `ttype_to_op` has no Rust counterpart.
* C bugs (from reading): `lfind_index` dereferences `*lb` before its `if (lb)` check (the check tests the wrong pointer,
  `lb` instead of `*lb`) and subtracts the size of the block it moved *to* rather than the one it left; and `lget_element` ignores `lfind_index`'s error; `parse_simple_main_func` is an `int`
  function with an empty body.
* C `char` is signed here: `ttype_one_char` / `starts_operator` on bytes >= 128 see negative values (harmless for
  these switches, but `isdigit` on a negative `char` other than `EOF` is UB in C).
* Tool gaps: libc `ctype.h` (`isdigit`, `isalnum`: 2 functions), `char` element/scalar type and Rust enums in the
  DSL (normalised away), `FILE*` I/O, strings, pointers to pointers.

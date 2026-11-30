# impcheck (CRUST-bench) — trusted LRAT proof checker: byte / clause utilities

Source: CBench/impcheck/src/trusted/*.c (~70 functions over 13 files; tests not counted); prescribed
interface: RBench/impcheck/src/interfaces/*.rs (15 files).

## Slice (`slice/impcheck_slice.c`, verbatim + `//@ requires`)
From `trusted_utils.c`: `trusted_utils_copy_bytes`, `trusted_utils_equal_signatures`,
`trusted_utils_calloc` (+ the `exit_oom` prototype: its body logs a string and exits, unreachable
because allocation succeeds in the model); from `lrat_check.c`: `clause_init` (calls
`trusted_utils_calloc`). Typedefs `u64/u32/u8` and `SIG_SIZE_BYTES` from `trusted_utils.h`.
4 functions.

## Excluded
* All of `lrat_check.c` except `clause_init`, `top_check.c`, `trusted_checker.c`, `confirm.c`,
  `siphash.c`, `hash.c`: mutable globals (`clause_table`, `var_values`, siphash state `v0..v3`, `buf`, ...)
  and structs with pointer fields reached through them; `hash.c` stores `void *` values.
* `clauses_equivalent` (zero-terminated `int *` clauses: the Rust `&[i32]` length is "up to the first 0",
  which the DSL cannot state without a ghost length); `vec.c` (`trusted_utils_realloc` -> `realloc`).
* `trusted_utils.c` I/O (`FILE *`, `fread`/`fwrite`, `UNLOCKED_IO`), string helpers
  (`begins_with`, `try_match_arg/flag`, `sig_to_str`, `str_to_sig`), `exit_oom`/`exit_eof` (exit),
  `trusted_utils_malloc/realloc`; `writer.c`, `trusted_parser.c` (files, `char` stream parsing); the
  three `main_*.c`.

## Prescribed interface
`trusted_utils_copy_bytes(to: &mut [u8], from: &[u8], nb_bytes: u64)`,
`trusted_utils_equal_signatures(left: &[u8], right: &[u8]) -> bool` (signature = `u8[16]`, slices of
length 16), `clause_init(data: &[i32], nb_lits: i32) -> Vec<i32>`: used verbatim.
`trusted_utils_calloc<T>(nb_objs: u64, size_per_obj: u64) -> Vec<T>` is generic; the `void *` block cannot be
described, so its contract maps only the arguments (`fn trusted_utils_calloc(nb_objs: u64, size_per_obj: u64)`).
`clause_init`: the zero-terminated heap clause (`nb_lits` literals + 0) -> a `Vec<i32>` of the `nb_lits`
literals (`Post(VecView(Return, nb_lits, nb_lits + 1))`; the sentinel is implied by the length).

## Idioms
Pointer + count -> slice with the count kept; fixed-size signature array -> slice of 16; byte-equality
loop -> bool; heap array returned -> `Vec<i32>`; `calloc` wrapper with an out-of-memory exit.

## Reference contracts (N = 16)
20 obligations: 19 valid, 1 timeout. `trusted_utils_copy_bytes` and `trusted_utils_equal_signatures`
**certified** (unbounded proofs), `clause_init` **validated**, `trusted_utils_calloc` inconclusive (its
D-cut in `clause_init` timed out). `clause_init` observes nothing at the entry (`observations: []`): its
result is a pointer, and pointer-valued observations cannot be compared (`cannot compare PtrV with PtrV`),
so D says nothing about the returned clause.
During authoring A rejected `trusted_utils_calloc` without a precondition: `calloc(7, 2^63 + ..)`
overflows `size_t` (allocation fails -> `exit_oom`); fixed by bounding both factors.

## Faults
| fault | result |
|---|---|
| `copy_bytes`: source slice one byte short (`nb_bytes - 1`) | rejected by A (`nb_bytes = 0` wraps; alpha reads invalid memory) |
| `copy_bytes`: destination from `Pre` | rejected by A (beta_post must describe the post-state) |
| `equal_signatures`: only 8 of 16 bytes passed | rejected by B (not replayed natively: the slice does not link, `exit_oom` has no body) |
| `equal_signatures`: polarity inverted | accepted (information-preserving) |
| `clause_init`: Vec drops the last literal | rejected by A (`nb_lits = 0`: `nb_lits - 1` wraps) — rejected, though not for the dropped literal (no entry observation) |

## Findings
* **Interface problem**: `IntVec<'a> { capacity: u64, size: u64, data: &'a [u8] }` (vec.rs) stores an
  `int` vector as borrowed **bytes**: wrong element type and no ownership, so `vec_push` / `vec_reserve`
  (which reallocate) cannot be implemented on it.
* `trusted_utils_calloc<T>` / `trusted_utils_realloc<T>` are generic over `T` where the C is untyped.
* Tool gaps: mutable globals (most of the checker), pointer-valued observations (returned heap arrays),
  `realloc`, zero-terminated arrays, `FILE *` I/O.

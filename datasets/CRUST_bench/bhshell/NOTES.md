# bhshell (CRUST-bench) — a small Unix shell (almost entirely out of scope)

Source: `CBench/bhshell/src/*.c`, `src/include/*.h` (copied to `c/`); prescribed interface:
`RBench/bhshell/src/interfaces/*.rs` (copied to `rust_interface/`). about 20 C functions.

## Slice (`slice/bhshell_slice.c`)
`xmalloc` (verbatim from `c/xalloc.c`), the only function whose C is in the subset: `malloc`, with the
`fprintf`/`exit` failure branch dead under the checker's "allocation succeeds" assumption.

## Excluded
| C function(s) | blocking constructs |
|---|---|
| `xrealloc` | `realloc` |
| `get_string`, `get_args`, `destroy_args` | `da_append` macro → `xrealloc`; `char **` (pointer to pointer); `strlen`, `memcpy` on strings; Rust `String`/`Vec<String>` |
| `bhshell_read_line`, `bhshell_parse`, `new_command`, `destroy_command` | `getchar` (I/O), strings, `command` holds `char **` fields |
| `bhshell_loop`, `bhshell_execute`, `bhshell_launch`, `bhshell_cd/help/exit`, `bhshell_num_builtins`, `write_to_redirect`, `main` | `fork`/`exec`/`pipe`/`chdir`, global table of strings and function pointers, I/O |

## Prescribed interface
`fn xmalloc(size: usize) -> Vec<u8>` (C: `void *xmalloc(size_t)`).

## Reference contract (N = 4) — FINDING (DSL gap)
`beta_ret = Post(VecView(Return, size))` is rejected by A as ill-typed: `VecView needs a pointer to integers`.
The C result is `void *`, an untyped block (the front end types heap blocks at their first `T *` conversion,
which never happens inside `xmalloc`), and the DSL has no cast of a `void *` term to `u8 *`. So the
representation change `void*` block of `size` bytes → `Vec<u8>` of length `size` cannot be written; the status
`falsified` is a structural (type) failure, not a C counterexample. No faults were written.

## Findings
* DSL gap: `void *` results/parameters cannot be viewed as integer slices (also hamta's `hamt_fnv1_hash`).
* Semantics gap even if it could be written: the C block is uninitialised, so its contents are not a function of
  the input; only the length is meaningful. A contract would need "length only" (`Len(...) == size`) rather than
  equality of contents.
* Interface: RBench replaces raw allocation by `Vec<u8>`; `xrealloc(data: Vec<u8>, new_size) -> Vec<u8>` likewise
  (realloc unsupported).

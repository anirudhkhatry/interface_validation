# kairoCompiler (CRUST-bench) — toy C compiler front end; only the byte buffer reader is in scope

Source: `CBench/kairoCompiler/` (`c/`, incl. `helpers/`); prescribed interface: `RBench/kairoCompiler/src/interfaces/*.rs`
(`rust_interface/`).

**Slice** (`slice/buffer_slice.c`, verbatim + `//@ requires`): `buffer_read`, `buffer_peek` (2 of ~120 C functions).

**Excluded**
* rest of `helpers/buffer.c`: `buffer_extend` / `buffer_need` / `buffer_write` (`realloc`), `buffer_printf*`
  (varargs + `vsnprintf`), `buffer_ptr` (returns the raw pointer; Rust `&[u8]` of unspecified length),
  `buffer_create` / `buffer_free` (allocation only; Rust returns the empty `Buffer`).
* `helpers/vector.c`: generic `void *` element storage with `esize`, `realloc`, `memcpy` of elements; Rust returns
  `Option<&mut [u8]>` views — void-pointer data out of the subset.
* `lexer.c`, `parser.c`, `token.c`, `node.c`, `cprocess.c`, `lex_process.c`, `compiler.c`: mutable globals
  (`lex_process`, `node_vector`, `current_process`), strings (`S_EQ`/`strcmp`, string literals), `FILE *`,
  `struct token` with an anonymous union (`cval`/`sval`/`inum`/...), function-pointer tables, varargs
  (`compiler_error`). Static helpers (`lex_get_escaped_char`, `is_hex_char`, `op_treated_as_one`, ...) are either
  static with no RBench counterpart or use `tolower` / string comparison.

**Prescribed interface**: `fn buffer_read(buffer: &mut Buffer) -> char`, `fn buffer_peek(buffer: &Buffer) -> char`,
with `pub struct Buffer {}` — **an empty struct**. Normalised: Rust `char` written `i8` (the DSL has no `char`;
the C returns a signed `char`, `-1` = end of buffer).

## Reference contracts (prescribed interface, N = 3) — FINDING: interface inadequate
10 obligations: 7 valid, **3 counterexamples**; both functions **falsified**.
* B (`buffer_read`, `buffer_peek`): two C buffers (`rindex = 3, len = 3` vs `rindex = 0, len = 3`) map to the same
  `Buffer {}` but must return `-1` vs `-5` — no Rust function with this signature can exist.
* D (`buffer_read`): the result and post-state merge outcomes the caller can tell apart (the advanced `rindex`).
This is the faithful mapping onto the prescribed signature (nothing of the C state *can* be represented in
`Buffer {}`); the counterexamples are an interface defect, not a contract error. Native replay is unavailable
for these witnesses (harness error `'CPtr' object has no attribute 'signed'` on a struct whose field is a pointer —
tool bug).

## Repaired interface (`reference/contracts_fixed.json`, checked without the prescribed interfaces)
`struct Buffer { data: Vec<i8>, rindex: i32 }` (`data = VecView(data, len)`; `msize` is capacity bookkeeping):
all obligations valid, both functions **certified**.

## Faults (on the repaired Buffer)
| fault | verdict |
|---|---|
| read index dropped from Buffer (bytes only) | rejected by B (both functions) and D |
| `buffer_read` post-state from `Pre` (index not advanced) | rejected by A (post-state correspondence) |
| `buffer_peek` EOF sentinel `-1` mapped to `0` | rejected by D (merges a `0` byte with end-of-buffer) |

## Findings
* **Interface**: RBench `Buffer` is empty; `buffer_read` / `buffer_peek` are unimplementable as prescribed (B).
* **C design issue** (visible in the D witness): the `-1` end-of-buffer sentinel is also a valid data byte
  (`0xFF`), so callers cannot distinguish EOF from a `0xFF` byte; Rust `char` / `Option<char>` would separate them.
* **C bug outside the slice**: `token_is_keyword` assigns instead of comparing
  (`token->type = TOKEN_TYPE_KEYWORD && S_EQ(...)`), overwriting the token type; RBench documents it
  ("Replicates the original bug") and passes `&mut Token`.
* Tool gaps: `realloc`, varargs, `void *` element storage, unions, mutable globals, strings; native-replay harness
  crashes on struct-with-pointer-field witnesses.

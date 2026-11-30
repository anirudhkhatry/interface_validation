# c-string (CRUST-bench) — length-carrying heap strings

Source: CBench/c-string/src/string_t.h (header-only, 17 functions); prescribed interface:
RBench/c_string/src/interfaces/string_t.rs.

## Slice (`slice/string_t_slice.h`, verbatim + `//@ requires`)
The custom-type `#define`s, `struct string_t { char *bytes; size_t size; }`, `new_string`, `string_len`,
`string_substr` (calls `new_string`). 3 of 17 functions.

## Excluded
* `new_string_from_bytes`, `string_bytes`, `string_eq`, `string_copy`, `string_concat`,
  `string_t_is_space_char`, `string_startswith`, `string_endswith`, `string_find`, `string_strip`,
  `string_split`, `string_split_by`, `string_join_arr` (13): `strlen` / `strcpy` / `strcmp` / `strcat`,
  NUL-terminated `const char[]` parameters (Rust `&str`), the `STRING_T_SPACE_CHARS` string table,
  `string_t **` arrays (pointers to pointers; Rust `Vec<StringT>`), a 512-entry local index array.
* `string_free`: Rust takes `StringT` by value (drop); nothing to compare.

## Prescribed interface (normalisation)
`StringT { bytes: Vec<u8>, size: usize }` is declared **`Vec<i8>`** in `types`: the C bytes are
`char` (signed) and the DSL can reinterpret a *slice* at the same width (`Slice(p, n) as &[u8]`) but not
a `Vec` (`VecView(..) as Vec<u8>` -> "Cast applies to integers (or same-width integer slices) only").
The representation is the same bit for bit. `string_t *` parameters -> `&StringT`
(`StringT { bytes: VecView(str.bytes, str.size, str.size), size: str.size }`); returned `string_t *`
-> owned `StringT` under `Post(..)`.

## Idioms
Struct pointer with a pointer field (`str->bytes`) and its length field; heap allocation of the struct
and of its byte block (`malloc` + `calloc`); substring copy loop.

## Reference contracts (N = 3)
9 valid, 2 counterexamples. `string_len` **certified**. `new_string`, `string_substr` **falsified by a
tool failure**, not by the mapping: check A "contract can be evaluated" fails with
`evaluation failed: 'heap#1->bytes'` — beta reads the `bytes` field of the *returned heap struct*
(`Return.bytes`, also `(*Return).bytes`), whose pointee block is not registered by the interpreter
(pointer fields are modelled for input structs `p->f`, not for structs the function itself allocates).
No C execution is involved (structural; not replayable).

## Faults (`string_len`)
| fault | result |
|---|---|
| `size` field dropped (`size: 0`) | accepted — correctly: `bytes` has length `size`, so `bytes.len()` still carries it |
| bytes view one byte short (`str.size - 1`) | rejected by A (`size = 0` wraps, alpha reads invalid memory) |
| result off by one (`Return + 1`) | accepted (information-preserving) |
(The tool failure on `new_string` / `string_substr` repeats in every fault run.)

## Findings
* **C bugs (by inspection)**: `new_string_from_bytes` allocates `strlen(bytes)` bytes (`calloc(size, 1)`)
  and then `strcpy`s `strlen + 1` bytes — a one-byte heap overflow (the NUL); `string_bytes` and
  `string_copy` do the same; `string_concat` `strcat`s into `first->bytes` (overflowing the first string's
  buffer and mutating a `const string_t *`); `string_strip` returns a copy when only one non-space character
  remains (`start_pos >= end_pos` instead of `>`).
* Interface: `string_bytes(str: &StringT) -> &str` (C returns a fresh heap copy, Rust a borrow — fine);
  `string_find(..) -> Option<usize>` encodes the C -1 sentinel; `string_split(.., arr_size: &mut usize)`
  keeps a redundant out-count next to the `Vec`.
* Tool gaps: `Vec` element reinterpretation (`char` -> `u8`); pointer fields of heap structs created by the
  function (`Return->bytes`); strings (13 functions).

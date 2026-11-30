# libutf (CRUST-bench)

Source: CBench/libutf (`include/utf.h`, `src/**`); prescribed interface: RBench/libutf/src/interfaces/libutf_utf.rs
(`libutf_string.rs`, the growable string API, is out of scope).

## Slice (c/libutf_slice.c = verbatim concatenation of 16 source files)
Lengths: `utf8_length_from_latin1, utf8_length_from_utf32, utf16_length_from_utf8, utf16_length_from_utf32,
utf16_length_from_latin1, utf32_length_from_utf8, utf32_length_from_latin1, latin1_length_from_utf8,
latin1_length_from_utf32`; validation: `utf32_validate, ascii_validate, utf8_validate`; conversion:
`latin1_convert_to_utf32, utf32_convert_to_latin1, latin1_convert_to_utf8, utf8_convert_to_latin1`.

Mappings: `(const T *data, size_t len)` -> `data: &[T]` via `Slice(data, len)`; C `bool` -> `Return != 0`; the
caller's result buffer -> `result: &mut [U]` via `SliceMut(result, cap)` with the worst-case capacity in D
(`len`, or `len + len` for latin1 -> utf8) and `beta.post.result = Post(SliceMut(result, cap))`. All 16 are
independent entry points (no data-flow edges between them).

## Excluded
* Everything using `utf_is_be()` / `utf_swap_uint16` (all UTF-16 converters/validators, `utf8_length_from_utf16le`,
  ...): `utf_endianness()` reads a `union` -> unsupported.
* `utf32_convert_to_utf8`, `utf8_convert_to_utf16le`, `utf8_convert_to_utf32`: `memcpy(&v, data + pos, 8)` into a
  local `uint64_t` (address of local + reading a byte buffer as a 64-bit word) is reached for `len >= 2`.
* `src/utf8/string.c` (`utf8_string_t`, malloc'd growable buffers).

## Validation (N = 3), after the C front-end extension (commit 1299f13)
64 obligations, all **valid**; all 16 functions **validated** (array inputs, so not certified), 15.6 s.
(An earlier run, before 1299f13, failed 4 functions with a tool error: binary literals `0b...` were parsed as octal.)
Note: the 16-byte vectorised fast paths (`pos + 16 <= len`) are never reached with N = 3.

## Faults (failures new w.r.t. the reference run)
| fault | verdict |
|---|---|
| `utf8_length_from_latin1`: `Slice(data, len - 1)` | rejected by A (underflow at `len = 0`) |
| `latin1_convert_to_utf32`: result from `Pre` | rejected by A4 |
| `utf32_convert_to_latin1`: expected result `len - 1` units | rejected by A |
| `utf32_validate`: polarity inverted | **accepted** (intent gap) |
| `latin1_convert_to_utf8`: buffer `len` instead of `2*len` | rejected by D: `data=[129]` vs `[128]` both map to result `[194]`, but C writes `[194,129]` vs `[194,128]` (the second output byte is lost) |

## Findings
No interface-level problems in the slice; the RBench signatures (slices for buffers) are adequate when the result
slice has the C worst-case capacity, and an under-sized result slice is caught by D.

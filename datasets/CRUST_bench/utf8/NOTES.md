# utf8 (CRUST-bench) — UTF-8 character validation (expressiveness gap)

**Slice** (`slice/utf8_slice.c`, verbatim + `//@ requires`): `utf8_char_validity`,
`validate_utf8_char`, `is_utf8_char_boundary`.

**Excluded**: everything taking/returning `utf8_string`, `utf8_char`, `owned_utf8_string`,
`utf8_char_iter` (structs holding run-time `const char*`), `validate_utf8`/`make_utf8_string*`
(NUL-terminated scanning, strlen, malloc), `unicode_code_point` (utf8_char), `slice_utf8_string`.
The original relies on a NUL terminator; the slice's precondition instead requires
`offset + 4` readable bytes (`requires offset < 4096 && valid(str, offset + 4)`).

**Prescribed interface**: `validate_utf8_char(bytes: &[u8], offset: usize) -> Utf8CharValidity`,
`is_utf8_char_boundary(bytes: &[u8]) -> bool`.

## Reference contracts (prescribed interface) — FINDING (DSL gap)
2 counterexamples (check A): `Slice(str, …)` over `const char*` has type `&[i8]`; Rust expects
`&[u8]`. The DSL has no element-wise cast over slices, so the `char` → `u8` representation
change cannot be written. Not a fault of the prescribed interface.

## `&[i8]` variant (`reference/contracts_fixed.json`; validated in a scratch copy whose
fixed interfaces use `&[i8]`)
8 obligations, all valid: `validate_utf8_char` validated, `is_utf8_char_boundary` certified.
Lesson: the first precondition `valid(str, offset + 4)` was rejected by A (UB in D):
`offset = 2^64 − 2` wraps `offset + 4` to 2 and `str[offset]` reads out of bounds; fixed by
bounding `offset` first.

## Faults (on the `&[i8]` variant)
| fault | result |
|---|---|
| next_offset := input offset | rejected by D |
| only the lead byte passed (`Slice(str, offset + 1)`) | rejected by B |
| validity polarity flipped | accepted (intent gap) |

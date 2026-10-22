# libbase122 (CRUST-bench) — illegal-character lookup table (unsupported construct)

**Slice** (`slice/base122_slice.c`, verbatim + `//@ requires`): `illegals[]` table, `is_illegal`,
`get_illegal_index`.

**Excluded**: `base122_encode`, `base122_decode`, `write_last_7`, util.h's `bitreader_read` /
`bitwriter_write` (structs holding run-time pointers, error-message strings), `strncpy_safe`.

**Prescribed interface**: `is_illegal(val: u8) -> bool`, `get_illegal_index(val: u8) -> u8`.
Precondition for `get_illegal_index`: `val` is one of the six illegal bytes (C asserts otherwise).

## Reference contracts — BLOCKED
`static unsigned char illegals[]` is not `const`, so the front end treats it as a mutable global
(unsupported) even though it is never written. Verdicts: 2 valid (A1), 6 unsupported; statuses
inconclusive.

## Scratch variant with `static const unsigned char illegals[]` (not part of the dataset)
8 obligations, all valid; both functions validated (loop over the table).
Faults on that variant: polarity flip of `is_illegal` accepted (intent gap); dropping the
precondition accepted (with `assert` as a no-op, C returns 255 for legal bytes, which is still a
defined, realizable behaviour); 1-based index accepted (information-preserving); returning the C
int instead of `bool` rejected by A.

## Findings
- Lookup tables declared without `const` block the model: a const-ness inference for file-scope
  arrays that are never written would make this project checkable.

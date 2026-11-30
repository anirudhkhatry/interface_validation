# libtinyfseq (CRUST-bench) — FSEQ header decoding (out of scope: enum results, `uint8_t **ep`)

Source: CBench/libtinyfseq/tinyfseq.h (single-header library, 7 functions); prescribed interface:
RBench/libtinyfseq/src/interfaces/tinyfseq.rs.

## Slice (`slice/tinyfseq_slice.c`, verbatim + `//@ requires`)
`TFUint24_read` (static helper, no RBench counterpart; given its own signature
`fn tf_uint24_read(bd: &[u8]) -> u32` and made an entry point) and `TFChannelRange_read`
(calls it twice), with `TFError` and `TFChannelRange`.

## Excluded / blocking constructs
Every public function has the same two blockers:
* the end-pointer out-parameter `uint8_t **ep` (C pointer to pointer; Rust `ep: Option<&mut &[u8]>`).
  The checker rejects the C (`unsupported: parameter type unsigned char**`), and the DSL cannot
  write the Rust side either (an `Option` of a `&mut` slice reference is not a `&mut` parameter
  for `beta_post`);
* the result `TFError`, a Rust `enum` (no enums in the DSL; normalised here to the C value as `i32`).
In addition `TFHeader_read`, `TFCompressionBlock_read`, `TFVarHeader_read` fill struct fields by
`__builtin_memcpy(&header->field, &bd[k], sizeof field)` (byte copies into `u16`/`u32`/`u64`
fields: type punning, endianness-dependent), and `TFHeader.compressionType` is the Rust enum
`TFCompressionType`; `TFError_string` returns string literals; `TFCompressionType_valid` is a
static helper (switch over the enum) without counterpart.

## Prescribed interface
`fn tf_channel_range_read(bd: &[u8], channel_range: &mut TFChannelRange, ep: Option<&mut &[u8]>) -> TFError`
is not expressible, so `migration.json` has no `fixed_interfaces`; the reference contract for
`TFChannelRange_read` is **partial** (drops `ep`, `TFError` as `i32`) and only documents the
intended mapping (`bd` → `Slice(bd, bs)`, `bs` implied by the slice length, fields renamed to
snake case).

## Reference contracts (N = 4)
12 obligations: 6 valid, **6 unsupported** (`uint8_t **`). Both functions **inconclusive**
(`TFUint24_read`'s own A/B/D-entry obligations are valid; its D-cuts inside
`TFChannelRange_read` are unsupported).

## Faults
| fault | verdict |
|---|---|
| TFUint24_read: only 2 bytes passed | **rejected B** |
| TFUint24_read: result narrowed to u16 | **rejected D** |

## Findings
* RBench interface: `bs` (C `int`) disappears into the slice length — fine; but `TFError` as a
  Rust enum plus `Option<&mut &[u8]>` make the whole public API unreachable for the checker.
* C (by reading): `TFUint24_read` computes `bd[2] << 16` on a promoted `int` (fine, < 2^24);
  `TFVarHeader_read` checks `bs < varHeader->size` only when `vd != NULL`, so `*ep = bd + size`
  may point past the buffer when `vd == NULL` (pointer arithmetic beyond the object: UB if
  `size > bs`).
* Tool gaps: pointers to pointers; Rust enums; `&mut &[T]` / `Option<&mut T>` out-parameters.

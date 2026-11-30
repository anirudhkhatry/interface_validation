# libwecan (CRUST-bench) — CAN signal extraction / insertion

Source: CBench/libwecan/src/libwecan.c (+ include/libwecan.h); prescribed interface:
RBench/libwecan/src/interfaces/libwecan.rs.

## Slice (`slice/libwecan_slice.c`, verbatim + the `#define`s of the header + `//@ requires`)
`compute_indexes`, `frame_to_local` (static helpers), `extract`, `insert` (public).
4 of 12 C functions. Call graph: `extract`/`insert` -> `compute_indexes`, `frame_to_local`;
4 data-flow edges (`compute_indexes` out-parameters -> `frame_to_local` indexes) and 2 argument
edges (`frame` forwarded).

Domain (`requires`): an 8-byte classic CAN frame, `1 <= len <= 57` (`len = 0` makes
`1 << (len - 1)` a negative shift for signed signals and `msb = lsb - 1` wraps; `len > 57` can make
the copied byte span exceed the 8-byte local `target`), `startbit <= 63`, and the signal must fit in
the frame: Intel `startbit + len <= 64`; Motorola: for `startbit` in byte k, `len <= startbit + 57 - 16k`
(written as 8 disjuncts because annotations have only `+`/`-`).

## Excluded
* `encode_uint64_t`, `encode_int64_t`, `encode_double`, `encode_float`, `decode_*` (8 functions):
  `double factor, offset` and floating-point arithmetic.

## Prescribed interface
`extract(frame: &[u8], startbit: u16, len: u8, signedness: u8, endianness: u8) -> u64`,
`insert(frame: &mut [u8], startbit: u16, len: u8, can_value: u64, endianness: u8)` — used verbatim.
`compute_indexes` / `frame_to_local` are `static` and have no RBench counterpart; their contracts use
signatures of my own (`compute_indexes(startbit, len, endianness) -> (u16, u16, u16)`: three write-only
out-parameters returned as a tuple; `frame_to_local(frame: &[u8], lsb: u16, msb: u16, endianness: u8) -> u64`).

## Idioms
Raw frame pointer -> `&[u8]` of length 8; in/out frame -> `&mut [u8]` with `Post(...)`; write-only
out-parameters -> tuple result; byte-wise copy into a `uint64_t` through `(uint8_t*)&target`.

## Reference contracts (N = 8)
13 valid, 15 **unsupported**; all 4 functions **inconclusive**.
* `frame_to_local` (and through it `extract`, `insert`): `dest = (uint8_t*) &target` reinterprets a
  `uint64_t` local as bytes -> `CUnsupported: pointer cast reinterprets a size_t region as unsigned char
  (type punning across element sizes is not modelled)`.
* `compute_indexes`: A, B and the E conversions on its edges into `frame_to_local` are valid, but it is
  inconclusive because its D-cuts inside `extract`/`insert` are unsupported (same cause).

## Faults (`reference/faults.json`, all on `compute_indexes`)
| fault | result |
|---|---|
| `offset_lsb` from the pre-state (`Pre` instead of `Post`) | rejected by B (natively confirmed) |
| endianness dropped (`alpha.endianness = 4 as u8`, always Intel) | rejected by B (natively confirmed: startbit 7, len 10, Intel vs Motorola) |
| `byte_idx_lsb` / `byte_idx_msb` swapped in the tuple | accepted (information-preserving) |
| `byte_idx_msb` off by one in the result | accepted (information-preserving) |

## Findings
* Tool gap: byte-level access to a scalar local (`(uint8_t*)&target`) blocks the two public functions.
* C behaviour worth noting (not checked, the functions are unsupported): `insert` does not mask
  `can_value` to `len` bits, so a value wider than the signal overwrites neighbouring signals in the
  frame; `extract`/`insert` silently read/write out of bounds when the signal does not fit in the
  frame (no length parameter in C; the Rust slice carries one).
* Prescribed interface adequate for the in-scope part (u8 constants `INTEL`/`MOTOROLA`/`SIGNED` kept as `u8`).

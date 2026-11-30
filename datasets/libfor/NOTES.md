# libfor (CRUST-bench) — frame-of-reference size computation and bit-width-0 kernels

Sources: `c/for.c` (19 functions), `c/for-gen.c` (396 generated pack/unpack/linsearch kernels),
`c/for.h`; prescribed interface: `rust_interface/forLib.rs`, `rust_interface/for_gen.rs`.

## Slice (`slice/for_slice.c`, verbatim + `//@ requires`; macros `METADATA`, `INLINE`, `CLZ` copied from for.c, `#include <assert.h>` kept for the native replay)
`required_bits`, `for_compressed_size_bits`, `for_compressed_size_unsorted`,
`for_compressed_size_sorted` (for.c) and `unpack0_8`, `pack0_x`, `unpack0_x`, `linsearch0_x`
(for-gen.c). 8 of 415 functions. 2 data-flow edges: `required_bits → for_compressed_size_bits.bits`
inside both `for_compressed_size_unsorted` and `for_compressed_size_sorted` (identity, u32 → u32).

## Excluded (checked on a scratch copy, not part of the dataset)
* `packN_*` (N >= 1): `memcpy(out, &tmp, length)` copies a `uint32_t` into a byte buffer →
  `CUnsupported: memcpy between differently typed regions`.
* `unpackN_*`, `linsearchN_*` (N >= 1), `for_select_bits`, `for_append_bits`, `for_uncompress`,
  `for_compress_unsorted/sorted` (`*(uint32_t *)(out + 0) = m`): `uint32_t *in32 = (uint32_t *)in`
  → `CUnsupported: pointer cast reinterprets a unsigned char region as unsigned` (type punning).
* `for_compress_bits`, `for_uncompress_bits`, `for_linear_search_bits`: dispatch through the
  static tables of function pointers `for_pack32[bits](...)` → `call to unknown function`.
* `for_append_impl` / `for_append_*`: function-pointer argument (`append_impl`) plus `malloc` and
  the type-punned callees; `for_lower_bound_search*`: calls `for_select_bits`.
* `pack0_8/16/32`, `unpack0_16/32`, `linsearch0_8/16/32`: same shape as the sliced width-0 kernels
  (omitted for brevity; `unpack0_32` would need N = 32).

## Prescribed interface (normalisation)
Taken as is. C `const uint32_t *in` + `uint32_t length` → `input: &[u32]` **and** `length: u32`
(the prescribed signatures keep the redundant length: `alpha.input = Slice(in, length)`).
The width-0 kernels ignore their `in` / `out` buffers: the unread side is passed as an empty
slice (`Slice(in, 0)`, `SliceMut(out, 0)`; needs `ValidRegion(in, 0)` — the first version
without it was rejected by A, "alpha reads only memory that D makes valid", for a NULL `in`).
`int *found` → `&mut i32` with `beta_post = Post(*found)` (left unchanged when not found).

## Idioms
Pointer + length → slice; out-array → `&mut [u32]` with `Post(...)`; C `assert(bits <= 32)` →
precondition; `__builtin_clz` (guarded against 0); u32 wrap-around (`b * 32 * bits`).

## Reference contracts (N = 8, ~100 s)
50 obligations, all **valid**. Certified: `pack0_x`, `linsearch0_x`,
`for_compressed_size_unsorted` (the min/max loop proved for every length); validated:
`unpack0_8`, `unpack0_x`, `required_bits`, `for_compressed_size_bits`, `for_compressed_size_sorted`.

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| `for_compressed_size_unsorted`: input slice one element short (`Slice(in, If(length == 0, 0, length - 1))`) | rejected by B (the last element changes the bit width; natively confirmed) |
| `linsearch0_x`: `found` from `Pre` instead of `Post` | rejected by A (post-state correspondence) |
| `unpack0_x`: output covers only `length - 1` values | rejected by D (the last output differs; natively confirmed) |
| `for_compressed_size_sorted`: only the first element passed | rejected by B (natively confirmed) |

An earlier version of faults 1, 3, 4 used unguarded `length - 1` / `Slice(in, 1)`: those were
rejected by A only because `length = 0` makes the slice read out of bounds; the guarded forms
above exercise the semantic checks.

## Findings
* Prescribed interface adequate for the slice (the redundant `length` parameters are harmless).
* Not checked: the C relies on little-endian type punning everywhere (for-gen.c: "will not work
  on big-endian architectures"); a safe Rust port must use `u32::from_le_bytes`.
* Tool gaps: byte/word type punning and `memcpy` between differently typed regions (~390 kernels
  plus 10 for.c functions); calls through static tables of function pointers (3 functions).

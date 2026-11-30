# libpsbt (CRUST-bench) — Bitcoin PSBT: compactsize encoding

Source: CBench/libpsbt (compactsize.c, common.h, result.h, base64.c, psbt.c, tx.c); prescribed
interface: RBench/libpsbt/src/interfaces/{compactsize,base64,psbt,tx}.rs.

## Slice (`slice/compactsize_slice.c`, verbatim + `//@ requires`)
`compactsize_peek_length`, `compactsize_length`, `serialize_u8/u16/u32/u64` (static helpers),
`compactsize_write`. 7 of ~50 C functions. `htole16/32/64` (from `<endian.h>`, which the front end
does not see) are inlined as the identity casts they are on a little-endian glibc host.

## Excluded
* `compactsize_read`, `deserialize_*`: write the mutable global `psbt_errmsg` (READERR) and
  `memcpy(&data, src, n)` into a scalar local; Rust returns `(u64, PsbtResult)` with a Rust enum.
* `base64_encode` / `base62_encode` / `base_encode`: tables initialised from string literals,
  NUL terminator, `size_t *out_len` -> `Option<usize>` (would be in scope only without the tables);
  `base64_decode`: 256-byte local table + `memset` + string tables.
* `psbt.c` (records, state machine, hex/base64 codecs: `struct psbt` with pointer fields, Rust enums
  `PsbtState`/`PsbtResult`/`PsbtScope`, `psbt_errmsg` global, `FILE *`, `toupper`/`isxdigit`),
  `tx.c` (`u8 **cursor`, `*(u32*)cursor` type punning, callbacks with `void *user_data`), `cli.c` (I/O).

## Prescribed interface
`compactsize_peek_length(u8) -> u32`, `compactsize_length(u64) -> u32` verbatim;
`compactsize_write(dest: &mut [u8], size: u64)`: `dest` mapped as `SliceMut(dest, 9)` (a buffer of at
least the largest compactsize). The static `serialize_*` helpers have no RBench counterpart; their
write-only out-buffer is mapped to a returned value (`u8` / `Vec<u8>` of 2, 4, 8 bytes): mapping it as an
in/out `&mut [u8]` made check E report spurious flow failures (`serialize_u8 -> serialize_u16.dest`: the
consumer's alpha reads bytes it never reads in C).

## Idioms
Width-tiered length prefixes (`sizeof` arithmetic); byte serialisation through `memcpy` from a scalar
local; `htole*` endianness macros.

## Reference contracts (N = 9)
18 valid, 20 **unsupported**. `compactsize_peek_length`, `compactsize_length` **certified**;
`serialize_u16/u32/u64` and `compactsize_write` inconclusive: `memcpy(dest, &data, sizeof(data))`
-> `CUnsupported: memcpy between differently typed regions`; `serialize_u8` inconclusive (its D-cuts in
`compactsize_write` are unsupported).

## Faults
| fault | result |
|---|---|
| `compactsize_length` input narrowed to 32 bits | rejected by B (natively confirmed) |
| `compactsize_peek_length` declares `chsize: i8` | rejected by A (prescribed signature) |
| `compactsize_length` result off by one | accepted (information-preserving) |
| `serialize_u8` byte from the pre-state | rejected by B (natively confirmed) |

## Findings
* **C bug (confirmed natively, outside the checker)**: `compactsize_write` writes the marker byte and
  then serialises the value **at the same address** (`serialize_u8(dest, 253); serialize_u16(dest, size);`),
  so the marker is overwritten: `compactsize_write(b, 300)` produces `2c 01 00` instead of `fd 2c 01`
  (compiled with gcc, glibc). The output does not round-trip through `compactsize_read`. The checker cannot
  see it here because the serialisers are unsupported (memcpy from a scalar local); a faithful contract
  for `compactsize_write` would only state the bytes written, and a round-trip obligation would need
  a spec of `compactsize_read`.
* Tool gaps: memcpy between a scalar local and a byte buffer (4 functions here); mutable globals
  (`psbt_errmsg`, every error path); Rust enums (`PsbtResult` and all PSBT state types); string tables.

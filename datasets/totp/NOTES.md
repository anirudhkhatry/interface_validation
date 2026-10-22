# totp (CRUST-bench) — byte-order and rotation helpers

**Slice** (`slice/totp_slice.h`, verbatim static inline functions from `c/totp.h` + `//@ requires`):
`unpack32`, `unpack64` (calls `unpack32` twice on `&a[0]`, `&a[4]`), `pack32`, `rotl`.

**Excluded**: `sha1` (80-word message schedule, static const table; feasible after the front-end
extension but very large), `hmac_sha1` (196-byte local buffer + two sha1 calls), `hotp`, `totp`,
`from_base32` (NUL-terminated string), `std.c` (libc re-implementations), `main.c` (I/O).

**Prescribed interface** (`rust_interface/totp.rs`) normalised: `&[u8; 4]` / `&mut [u8; 8]` are
written `&[u8]` / `&mut [u8]` (the DSL has no fixed-size array types); the fixed length is
enforced by `Slice(a, 4)` / `SliceMut(a, 8)` in alpha and `ValidRegion` in D.

**Idioms**: fixed-size C arrays (`uint8_t a[4]`) → Rust array references; out-array →
`&mut` with `Post(...)`; big-endian packing; bit rotation; callee via interior pointer.

## Reference contracts (N = 8)
16 obligations, all valid (0.2 s). `rotl` certified; `unpack32`, `unpack64`, `pack32`
validated (array inputs).

## Faults
| fault | result |
|---|---|
| unpack32 post-state uses `Pre` | rejected by A (post-state correspondence) |
| unpack64 maps only 4 of 8 bytes | rejected by D (bytes 4..7 changed but not represented) |
| pack32 reads only 3 bytes | rejected by B (result depends on `a[3]`) |
| rotl declares `n: u32` | rejected by A (prescribed signature) |

## Findings
- Prescribed interface adequate.
- C UB not modelled by the tool: `pack32` computes `a[0] << 24` on a promoted `int`, which is UB
  in C for `a[0] >= 128`; the interpreter does not check shift UB, so this is not reported.
  `rotl` is UB for `n == 0` (`x >> 32`); excluded by `requires n > 0 && n < 32`.

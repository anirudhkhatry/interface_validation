# aes128-SIMD (CRUST-bench) — AES-128 with SSE intrinsics

Source: `c/padding.c`, `c/aes.h` (the other C files are in CBench `src/`); prescribed interface:
`rust_interface/padding.rs` (and `aes.rs` for the constants).

**Slice** (`slice/padding_slice.c`, verbatim + `//@ requires`): `RemovePadding` (PKCS#7 padding
check). 1 of 14 defined C functions.

**Excluded**
- `g_mult`, `Sub`, `InvSub`, `Expansion`, `Shift`/`InvShift`/`Columns`/`InvColumns` (`_mm_sfence`,
  `_mm_prefetch`): SSE intrinsics (`__m128i`, `_mm_*`) — calls to unknown functions.
- `Shift`, `InvShift`, `Columns`, `InvColumns`, `Add`, `Sub`, `InvSub`: 2-D array parameter
  `uint8_t state[4][Nb]` (a pointer to arrays; Rust `&mut [[u8; NB]; 4]` — no nested array/slice
  types in the DSL either).
- `Cipher`, `InvCipher`: local 2-D array `uint8_t state[4][Nb]` (multi-dimensional local arrays
  unsupported) and casts `(uint8_t(*)[Nb])&w[...]`, plus the callees above.
- `PadBuffer`: `uint8_t **output` (pointer to pointer), `_mm_malloc`; Rust `&mut Vec<u8>` out-param.
- `base64_encode`: returns a `char*` string (Rust `String`); `g_mult_sse*`, `Columns_sse`: declared,
  never defined.

**Prescribed interface**: `fn remove_padding(input: &[u8], input_len: usize) -> usize` — used
unchanged; `input_len` is redundant with the slice length, and the contract passes the C length
for both (`Slice(input, inputLen)`, `inputLen`).

**Idioms**: pointer + length → slice (+ explicit length); early-exit validation loop.

## Reference contracts (N = 4)
5 obligations, all valid (4 s); `RemovePadding` **certified** (unbounded proof of the loop).

## Faults
| fault | result |
|---|---|
| slice one byte short (`Slice(input, inputLen - 1)`) | rejected by A (alpha reads outside D when `inputLen = 0`: the length wraps) |
| result read as the pad length (`beta = inputLen - Return`) | rejected by D (natively confirmed: `[]` → 0 and `[3,3,0]` → 3 both map to 0) |
| `input_len: u32` instead of `usize` | rejected by A (prescribed signature) |

## Findings
- **C bug (defined but wrong)**: when the last byte `padValue` (1..16) exceeds `inputLen`, the C
  computes `inputLen - padValue` in `size_t`: the loop start wraps (the loop is skipped) and the
  function *returns* the wrapped value, e.g. `RemovePadding({5}, 1) = 18446744073709551612`
  (natively confirmed). The faithful contract keeps this (`beta = Return`); a Rust port with
  `input_len - pad_value` panics in debug builds, so the implementation must use `wrapping_sub` to
  match — or the interface owner should decide the C behaviour is a bug. The checker accepts the
  contract (wrap-around is defined C); it is the test generator (`wraps.py`) that would surface it.
- Most of the project is out of scope (SSE intrinsics, 2-D arrays); the RBench interface replaces
  `uint8_t state[4][Nb]` by `&mut [[u8; NB]; 4]`, which the DSL cannot express.

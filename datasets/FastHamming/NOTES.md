# FastHamming (CRUST-bench)

Source: CBench/FastHamming/src (`fast_hamming.{c,h}`); prescribed interface: RBench/FastHamming/src/interfaces/fast_hamming.rs.
Hamming SECDED encoding of 15-byte blocks into 16 bytes, and decoding with single-bit correction.

## Slice — all 5 functions
| C | Rust target | prescribed? |
|---|---|---|
| `bool hecc_encode(const uint8_t *inbuf, size_t insize, uint8_t *outbuf, size_t *outsize)` | `fn hecc_encode(input: &[u8]) -> Vec<u8>` | yes |
| `bool hecc_decode(...)` | `fn hecc_decode(input: &[u8]) -> Option<Vec<u8>>` | yes |
| `static uint8_t log2uint8(uint8_t v)` | `fn log2uint8(x: u8) -> u8` | yes |
| `static void hecc_encode_impl(in, out, insize)` | `fn hecc_encode_impl(input: &[u8], output: &mut [u8])` | no: RBench uses `&[u8; 15]` / `&mut Vec<u8>` (fixed-size array types are not expressible in the contract syntax) |
| `static bool hecc_decode_impl(in, out, insize)` | `fn hecc_decode_impl(input: &[u8], output: &mut [u8]) -> bool` | no (RBench `&[u8; 16]`) |

Key mappings: the C *caller-buffer + capacity* protocol becomes a returned `Vec`:
`requires *outsize >= insize + 1`, `beta.ret = Post(VecView(outbuf, *outsize))`, and the obligation `Return != 0`
states that C succeeds under that capacity. Decode: `If(Return != 0, Some(Post(VecView(outbuf, *outsize))), None)`.
Idioms: ptr+len -> slice, out buffer + size -> `Vec`, status -> `Option`, `__builtin_parity`, `__builtin_clz`,
local `uint8_t buf[15] = {0}`, `__attribute__((nonnull))`.

## Bounds
The bit loops run `8 * insize` + 2..3 iterations; with the unrolling bound `L = N + 2`, N = 8 is used and the domains
are `insize <= 1` (encode) / `insize <= 2` (decode) so that **no path is cut by the bound** (checked by enumerating
paths: encode_impl 2 ret paths, decode 5 ret paths). Full 15-byte blocks are outside the bounded model.

## Validation (N = 8)
18 obligations, all **valid**; `log2uint8` certified, the others validated (array inputs). ~11 s.

## Findings
* **C precondition stronger than the buffer sizes suggest:** with `outbuf` of `insize` bytes, `hecc_decode_impl`
  can write outside it: input `{113, 247}`, `insize = 2`, 2-byte `outbuf` -> ASan heap-buffer-overflow at
  `fast_hamming.c:184` (confirmed natively; the error correction indexes up to byte 14). `hecc_decode` is safe
  because it decodes partial blocks into a local `buf[16]`. The true domain of the helper is a 16-byte output buffer
  (= RBench's `[u8; 16]`), which exceeds the bounded model; the reference contract keeps the weaker domain and the
  stage-1 checks **silently exclude** the UB path (no warning is produced — tool limitation).
* The RBench interface drops the C two-call protocol (`*outsize` too small -> `false` + required size); the contract
  makes this explicit through the domain.

## Faults
| fault | verdict |
|---|---|
| `hecc_encode` returns `outbuf[0..insize)` (drops the ECC byte) | **accepted** — the ECC byte is a function of the data bytes, so no information is lost; wrong output length is an intent error the checks cannot see |
| `hecc_decode` always `Some` | rejected by D (truncated input `insize = 1` vs empty input give the same `Some([])`) |
| `hecc_decode` bytes from `Pre` | rejected by A (`VecView` over the pre-state length reads invalid memory) |
| `hecc_encode` input `Slice(inbuf, insize - 1)` | rejected by A (underflow at `insize = 0`) |
| `log2uint8` off by one | **accepted** (intent gap) |

Unsupported constructs: none in the slice (all needed extensions were present).

## Update (main agent, after commit a870069)

* Check A now rejects domains that admit undefined behaviour of the C function. It reports
  `hecc_decode_impl`: the reference `requires` admits inputs on which C reads outside `outbuf`
  (the hazard previously found only with ASan). The reference contract is kept as is to show this;
  the fix is to require a 16-byte output buffer (`ValidRegion(outbuf, 16)`), which needs N >= 16.

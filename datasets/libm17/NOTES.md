# libm17 (CRUST-bench) — M17 radio protocol library; Golay encoder, soft-logic helpers, CRC

Source: CBench/libm17 (`m17.h`, `m17.c`, `math/math.c`, `payload/payload.c`, `phy/phy.c` copied to `c/`);
prescribed interface: RBench/libm17/src/interfaces/*.rs and `src/lib.rs` (`rust_interface/`).

## Slice (`slice/m17_slice.c`, verbatim + `//@ requires`)
13 of 44 C functions: from `math.c` `golay24_encode` (+ the `const encode_matrix[12]` table), `s_popcount`,
`q_abs_diff`, `int_to_soft`, `soft_to_int`, `add16`, `sub16`, `div16`, `mul16`, `soft_bit_XOR`, `soft_bit_NOT`,
`soft_XOR`; from `payload.c` `CRC_M17` (+ `const M17_CRC_POLY`). Annotations: `len <= 16` for `int_to_soft` /
`soft_to_int` (documented "Maximum length is 16"; beyond 31 the C shifts are UB) and `valid(p, n)` for arrays.
Call graph: `soft_XOR -> soft_bit_XOR -> {sub16, mul16, add16}`; 3 data-flow edges inside `soft_bit_XOR`
(`sub16 -> mul16.b`, `mul16 -> add16.a`, `mul16 -> add16.b`), all identity.

`golay_N12/` (+ `slice/golay_slice.c`) re-checks `golay24_encode` alone with N = 12: its loop has a fixed 12
iterations, so at the project bound N = 3 no execution fits ("inconclusive"); N = 12 would make the array functions
far too slow, and `N` is global per `migration.json`.

## Excluded
| C | blocking construct |
|---|---|
| `eucl_norm`, `slice_symbols`, `send_*` (m17.c, 5), RRC tables | `float` |
| `s_calc_checksum`, `s_detect_errors`, `golay24_sdecode`, `decode_LICH`, `encode_LICH` | `memcpy((uint8_t*)out, (uint8_t*)checksum, 24)` byte-copies of `uint16_t` arrays (type punning); 12/24/96-element local arrays, 12 x 12 nested loops (beyond any useful bound) |
| `reorder_bits`, `reorder_soft_bits`, `randomize_bits`, `randomize_soft_bits` | 368-element arrays indexed through the 368-entry `intrl_seq` table (bound) |
| `LSF_CRC`, `extract_LICH`, `unpack_LICH` | `lsf_t` with inline array fields + `memcpy` into a local buffer |
| `decode_callsign_*`, `encode_callsign_*` | `CHAR_MAP` string literal, NUL-terminated callsign strings |
| `conv_encode_*` (encode.c), `viterbi_*` (decode.c) | puncturing tables, mutable global Viterbi state (`prevMetrics`, `currMetrics`, `viterbi_history`, ...) |

## Prescribed interface (normalised)
Used verbatim except `fn soft_bit_xor` / `fn soft_bit_not` / `fn crc_m17` (Rust names of `soft_bit_XOR`,
`soft_bit_NOT`, `CRC_M17`). `crc_m17(input: &[u8])` drops the C `u16 len`: the slice carries it.

## Idioms
Pointer + length -> slice (with or without a kept length parameter), out-array -> `&mut [u16]` with `Post`,
saturating fixed-point arithmetic, const lookup table, nested helper calls.

## Reference contracts (N = 3, ~115 s)
78 obligations: **73 valid, 1 counterexample, 3 timeout, 1 unchecked** (golay24_encode, bound).
Statuses: **7 certified** (`s_popcount`, `q_abs_diff`, `soft_to_int`, `add16`, `mul16`, `soft_bit_NOT`, `CRC_M17` — the
array ones by unbounded proofs), **2 validated** (`int_to_soft`, `soft_bit_XOR`), **3 inconclusive** (`golay24_encode`:
bound; `soft_XOR`: B timeout; `sub16`: its D-cuts inside `soft_bit_XOR` time out — 32-bit products), **1 falsified**
(`div16`).
`golay_N12`: 5 obligations valid, `golay24_encode` **certified**.

* `div16` counterexample is real: `div16(a, 0)` divides by zero (natively confirmed with UBSan). Neither the C nor
  the prescribed `fn div16(a: u16, b: u16) -> u16` excludes `b == 0` (Rust would panic). Kept, as FastHamming.

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| `soft_XOR`: output from `Pre` | rejected by A |
| `int_to_soft`: result slice one short | rejected by D (natively confirmed) |
| `mul16`: product truncated to its low byte | rejected by C (both `mul16 -> add16` edges) and D (natively confirmed) |
| `CRC_M17` keeps the `len` parameter | rejected by A (prescribed signature) |
| `sub16`: operands swapped | **accepted** (information-preserving; intent gap) |
(every fault run also repeats the reference's `div16` finding.)

## Findings
* **C bug / interface gap**: `div16` is undefined for `b == 0`; the prescribed interface has no way to say so.
* **Interface problems (RBench, from reading)**: `reorder_soft_bits`, `randomize_soft_bits` take `[u8; 368]` while C
  uses `uint16_t` soft bits (16-bit values cannot be represented: lossy); `slice_symbols` takes `inp: &[u8; 184]`
  where C takes `float` (and writes `[u8; 368]` where C writes `uint16_t`); `decode_LICH(outp: &[u8; 6], inp: [u16; 96])` has an immutable output; `s_calc_checksum(out:
  &mut [u16], value: &[u16])` and `s_detect_errors(codeword: &[u16])` lose the fixed sizes 12 / 24.
* `soft_XOR` is called in C with `out == a` (`soft_XOR(checksum, checksum, soft_em, 12)` in `s_calc_checksum`); the
  `&mut [u16]` + `&[u16]` interface forbids that aliasing, so such callers need a copy. The DSL's regions are
  non-aliasing, so this is not checked here.
* **Tool gap (replay)**: the D-cut counterexamples of fault 3 (`mul16@soft_bit_XOR`) are reported "NOT reproduced
  natively (interpreter bug)". This is not an interpreter bug: `add16(mul16(a, ..), mul16(b, ..))` has unspecified
  argument evaluation order; the interpreter's call #1 is the left `mul16(a, 0xFFFF - b)` while gcc evaluates the right
  argument first, so the native wrapper that cuts the first dynamic call cuts `mul16(b, 0xFFFF - a)` (witness:
  `cut!arg0 = 33830 = b`, `cut!arg1 = 32573 = 0xFFFF - a`). The cut call should be identified by call site, not by
  dynamic order.
* Tool gaps: global `N` (a fixed 12-iteration loop next to array functions); 32-bit nonlinear products time out
  (3 obligations); type punning via `memcpy` between `uint16_t` and `uint8_t*`.

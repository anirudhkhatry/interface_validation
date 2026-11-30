# csyncmers (CRUST-bench) — closed syncmers over DNA strings

Source: `CBench/csyncmers/src/closed_syncmers.h` (4 functions), `closed_syncmers_naive.h` (1).
Prescribed interface: `RBench/csyncmers/src/interfaces/closed_syncmers.rs`, `closed_syncmers_naive.rs`.

## Slice (`slice/csyncmers_slice.h`, verbatim)
`base_to_bits`, `complement_base` — 2 of 5 functions, no edges.

## Excluded
* `add_minimizer`, `compute_closed_syncmers`, `compute_closed_syncmers_naive`: `MinimizerResult`
  has an `unsigned __int128` field (the front end has no 128-bit integers; the DSL has `u128`
  only for `Sum`), the Rust side is `&mut Vec<MinimizerResult>` (a `Vec` of structs: the DSL's
  `VecView` covers integer regions only), the sequence is a `&str`; `fprintf(stderr, ...)`.

## Prescribed interface
`fn complement_base(base: u8) -> u8` used as is. `fn base_to_bits(base: char) -> u8`: the Rust
`char` type (a Unicode scalar value) is **not in the DSL** — the reference contract
(`reference/contracts.json`) is rejected structurally by A ("contract does not parse: unknown type
'char'"), the same kind of expressiveness gap as utf8's `&[u8]`. Variant
`reference/contracts_fixed.json` writes the parameter as `u8` (`alpha = base as u8`, the byte's
code point) and is checked without the prescribed signatures.

## Reference contracts (N = 2)
Prescribed: 6 obligations, 5 valid, 1 structural failure (`base_to_bits`: type `char`);
`complement_base` **certified**, `base_to_bits` falsified (structural only).
`u8` variant: 10 obligations, all valid, both **certified**.

## Faults (on the `u8` variant)
| fault | verdict |
|---|---|
| `complement_base`: codes >= 4 clamped to 0 before the call | rejected by B, natively confirmed |
| `base_to_bits`: high bit of the byte dropped | rejected by B (`'C'` = 67 vs -61), natively confirmed |
| `base_to_bits`: result off by one | accepted (information-preserving) |

## Findings
* DSL gap: Rust `char` (1 function); `unsigned __int128` / `u128` struct fields and `Vec` of
  structs (3 functions).
* Interface redundancy (not checked): the Rust signatures keep both `results: &mut Vec<_>` and
  `num_results: &mut i32` (and `add_minimizer(size: &mut i32)`), two sources of truth for the length.
* C bug by inspection (outside the slice, not checked): `compute_closed_syncmers_naive` has no
  `seq_len < K` guard (unlike `compute_closed_syncmers`), so `seq_len - K` wraps around as a `size_t`
  and the loop reads past the sequence.

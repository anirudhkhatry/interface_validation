# fleur (CRUST-bench) — Bloom filter; only the FNV-1 hash is in scope

Source: `CBench/fleur/{fnv,fleur,myutils}`; prescribed interface: `RBench/fleur/src/interfaces/{fnv,fleur,myutils}.rs`
(copied to `c/` and `rust_interface/`).

**Slice** (`slice/fleur_slice.c`, verbatim + `//@ requires`): `fnv1` (1 of 16 C functions).

**Excluded**
* every `fleur.c` function: `BloomFilter` embeds `header`, which has a `double p` field (floats are out of the
  subset; `fleur_join` and `fleur_check_header` also compare `p`); `fleur_fingerprint` takes a `uint64_t **`
  out-parameter (pointer to pointer); `fleur_add` / `fleur_check` call it via `&fp`; `fleur_initialize` uses
  `log`/`pow`/`ceil`; `*_to_file` / `from_file` / `print_*` are I/O.
* `getDigest` (`sprintf` into a string, `union fnvhash`; Rust `-> String`), `print_bin` (static local buffer, returns
  a string; Rust `-> String`).

**Prescribed interface**: `fn fnv1(buf: &[u8]) -> u64`, used unchanged.

**Idioms**: `char *` + length → `&[u8]` (`Slice(buf, buf_size) as &[u8]`); wrapping 64-bit arithmetic.

## Reference contracts (N = 3)
5 obligations, all valid (6 s); `fnv1` **certified** (loop summarised and proved for every length).

## Faults
| fault | verdict |
|---|---|
| slice one byte short (`Slice(buf, buf_size - 1)`) | rejected by A (alpha reads outside D: `buf_size = 0` wraps) |
| hash narrowed to `u32` | rejected by A (prescribed signature) |
| only the first byte hashed (`Slice(buf, 1)`) | rejected by B (natively confirmed) |

## Findings
* **Intent gap (C signedness quirk, not detectable by the contract)**: `h ^= buf[i]` XORs a *sign-extended*
  `char`, so for bytes ≥ 0x80 the C result differs from FNV-1 over unsigned bytes in the upper 56 bits
  (natively: byte 0x80 → C `509c42b379fe485f`, unsigned FNV-1 `af63bd4c8601b75f`). The faithful contract
  `beta = Return` obliges the Rust `fnv1(&[u8])` to reproduce the sign extension; an implementation of
  "FNV-1 over `&[u8]`" would fail the migrated tests. Behaviour of the C is kept as the reference.
* **C bug outside the slice**: `fleur_join` loops with an uninitialised counter (`for (uint64_t i; i < dst->M; i++)`)
  — undefined behaviour; not checkable here because of the `double` field.
* Tool gaps: `double` struct fields (whole `fleur.c`), pointer-to-pointer out-parameter, unions.

# gfc (CRUST-bench) — Speck block-cipher helpers

**Slice** (`slice/speck_slice.c`, verbatim macros + `speck_expand`, `speck_encrypt` + `//@ requires`).

**Excluded**: `F`, `fe`, `fe_inv`, `gfc_encrypt`, `gfc_decrypt` (struct `GFC` holds the run-time
pointer `uint32_t* speck_exp`; `F` also type-puns a `uint64_t` through `uint32_t*`),
`gfc_init` (double, sqrt/ceil, calloc), `gfc_destroy` (free). Rust `ror`/`rol`/`round` are C
macros (no C function to map).

**Prescribed interface** (`rust_interface/gfc.rs`) normalised: `&[u32; SPECK_KEY_LEN]` → `&[u32]`,
`&[u32; 2]` / `&mut [u32; 2]` → slices; lengths fixed in alpha (`Slice(K, 4)`, `SliceMut(S, 27)`).

**Idioms**: macro-heavy arithmetic (ROR/ROL with `sizeof`), local array `a[3]`, out-arrays,
27 fixed loop iterations (N = 27).

## Reference contracts (N = 27)
8 obligations, all valid (~41 s). Both functions validated.

## Faults
| fault | result |
|---|---|
| speck_expand maps 26 of 27 round keys | **timeout** (D undecided even with a 300 s budget and 290 s per query) |
| speck_encrypt gets the 4-word key instead of 27 round keys | rejected by B |
| speck_encrypt post-state uses `Pre` | rejected by A |

## Findings
- Prescribed interface adequate for the slice; `round_keys: &mut [u32]` leaves the length
  open on the Rust side (Rust callers may pass any length; the contract fixes 27).
- Cryptographic mixing makes the D query for a dropped last round key intractable.

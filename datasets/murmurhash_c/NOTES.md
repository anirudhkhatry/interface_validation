# murmurhash_c (CRUST-bench) — documented negative entry

Source: CBench/murmurhash_c (`murmurhash.{c,h}`); prescribed interface: RBench/murmurhash_c/src/interfaces/murmurhash.rs.

## Slice
`uint32_t murmurhash(const char *key, uint32_t len, uint32_t seed)` -> `fn murmurhash(key: &[u8], seed: u32) -> u32`.
`htole32` (in RBench) is not compiled in C (`MURMURHASH_WANTS_HTOLE32` undefined).

## Result: not validatable with the current tool
1. **DSL gap:** C `key` is a `const char *` (signed bytes); the prescribed Rust type is `&[u8]`. The contract
   `alpha.key = Slice(key, len)` is rejected by A: `Slice(key, len) has type &[i8], Rust expects &[u8]` — the term
   language has no element-wise cast for sequences. (With a non-prescribed `&[i8]` target, A and D pass and B times
   out at 30 s: two-copy queries over 32-bit multiplications of element-wise-equal arrays.)
2. **Memory-model gap:** the body reads the byte buffer through `(const uint32_t *)` (type punning, plus negative
   indices `chunks[i]`, `i = -l..-1`). With N = 3 (`len <= 3`) this loop never runs, so the bounded model only
   exercises the tail `switch`. Before commit 1299f13 a 4-byte key made z3 fail (`bvmul` sort mismatch); the extended front end now reports
   `CUnsupported: pointer cast reinterprets a unsigned char region as unsigned (type punning ...)`.

Replacement: gfc and libbase122 (suggested alternatives) belong to the other dataset batch; both are also outside the
subset (pointer inside struct, type punning, floats / strings and a mutable global table).

No `reference/faults.json` (no meaningful baseline).

## Update (main agent, after commit a870069)

* The DSL now has same-width slice casts; the contract uses `Slice(key, len) as &[u8]` and type-checks.
* The C body reads the byte key as `uint32_t` chunks (type punning across element sizes). The checker now
  reports these obligations with the explicit verdict **unsupported** (status `inconclusive`) instead of crashing.

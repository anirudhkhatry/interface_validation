# clhash (CRUST-bench) — SIMD hash; only the xorshift128+ seed generator is in scope

Source: CBench/clhash/src (`clhash.c`, `include/clhash.h`, copied to `c/`); prescribed interface:
RBench/clhash/src/interfaces/clhash.rs (`rust_interface/`).

## Slice (`slice/clhash_slice.c`, verbatim + `//@ requires valid(key, 1)`)
`xorshift128plus_init`, `xorshift128plus` — 2 of 18 C function definitions. No edges (no sliced function calls
another). **Neither has an RBench counterpart**: the Rust signatures are chosen here (`fixed_interfaces` is empty),
in the role of the private helpers behind RBench's `get_random_key_for_clhash` / `ClHasher::new`.

| C | Rust (chosen) | mapping |
|---|---|---|
| `void xorshift128plus_init(u64 key1, u64 key2, xorshift128plus_key_t *key)` | `fn xorshift128plus_init(key1: u64, key2: u64) -> XorShift128PlusKey` | pure out-parameter -> return value, `beta_ret = Post(XorShift128PlusKey { .. (*key) .. })` |
| `uint64_t xorshift128plus(xorshift128plus_key_t *key)` | `fn xorshift128plus(key: &mut XorShift128PlusKey) -> u64` | state pointer -> `&mut` struct, `beta_post = Post(..)` |

## Excluded
* `clhash` (prescribed `fn clhash(random: &[u8], stringbyte: &[u8]) -> u64`) and its 12 static helpers
  (`leftshift1/2`, `lazymod127`, `mul128by128to128_lazymod127`, `lazyLengthHash`, `precompReduction64(_si128)`,
  `simple128to64hashwithlength`, the four `__clmulhalfscalarproduct*`): SSE2/PCLMUL intrinsics over `__m128i`,
  `const char*` reinterpreted as `const uint64_t*` (type punning), `memcpy` of a partial word, alignment `assert`.
* `createLastWord`: `memcpy` into a `uint64_t` (punning bytes -> word).
* `get_random_key_for_clhash` (prescribed `fn(seed1: u64, seed2: u64) -> Vec<u8>`): `posix_memalign(&answer, ..)`
  (pointer to pointer), `void*` result viewed as `uint64_t*` while Rust returns the 1064 **bytes** (`u64` words ->
  little-endian bytes: element reinterpretation not expressible in the DSL).
* `fmix64`: only compiled under `BITMIX` (and declared `inline` without `static`); no RBench counterpart.
* `ClHasher` (C++ only in the header).

## Reference contracts (N = 2)
10 obligations, all **valid**; both functions **certified** (loop-free, scalar / single-struct inputs).

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| `xorshift128plus`: post state from `Pre` | rejected by A (beta.post must describe the post-state) |
| `xorshift128plus`: alpha `part2` read from `part1` | rejected by B (natively confirmed) |
| `xorshift128plus_init`: seeds swapped | **accepted** (information-preserving; intent gap) |
| `xorshift128plus_init`: returned key `part2 := part1` | rejected by D (natively confirmed) |

## Findings
* The prescribed RBench interface is almost entirely outside the modelled subset (SIMD, type punning,
  `posix_memalign`); only private helpers could be checked.
* RBench's `ClHasher { random_data: Vec<u8> }` drops the 16-byte alignment that `clhash` asserts
  (`((uintptr_t) random & 15) == 0`) and that `_mm_load_si128` needs: a `Vec<u8>` gives no alignment guarantee
  (not checkable here; noted from reading).
* Tool gaps: SIMD intrinsics, type punning (`char*` -> `uint64_t*`, `memcpy` into a scalar), pointers to pointers
  (`posix_memalign`), element-width reinterpretation (`u64` words -> `Vec<u8>`).

# carrays (CRUST-bench) — generic C array utilities

Source: CBench/carrays/src/{carrays.h, carrays.c, circ_array.h} (~24 functions + macro-generated
comparators); prescribed interface: RBench/carrays/src/interfaces/{carrays,circ_array}.rs.

## Slice (`slice/carrays_slice.c`, verbatim; one marked deviation)
`gca_roundup32`, `gca_roundup64` (comma-expression bit smearing), `gca_calc_GCD` (binary GCD
with the `SWAP` macro) — 3 functions, no edges.
**Deviation**: `SWAP` is `do { __typeof(x) _tmp = (x); ... }`; GNU `__typeof` is rejected by the
C parser (`C parse error: ... before: _tmp`), so `__typeof(x)` is written `uint32_t`, the type of
its only use (`SWAP(a,b)` in `gca_calc_GCD`).

## Not checkable (kept for documentation)
`slice/carrays_voidptr.c` + `reference/contracts_voidptr.json`: `gca_swapm`, `gca_reverse`,
`gca_cycle_left`, `gca_cycle_right` (prescribed `fn gca_reverse(ptr: &mut [u8], n: usize, es: usize)` etc.).
They take a generic `void *` array of `n` elements of `es` bytes and cast it to `char *`. A `void *`
parameter is an opaque context for the checker, so the natural mapping `SliceMut(_ptr, n)` (with
`es == 1`; `n * es` cannot be written: no `*` in the DSL) is rejected at type-check:
`SliceMut needs a pointer to integers: SliceMut(_ptr, n)`. `gca_cycle_left` also declares the
variable-length array `char tmp[es]`.

## Excluded
* `gca_capacity` (`realloc`, `size_t *size`), `gca_shuffle` / `gca_sample` (`drand48`, double),
  `gca_merge`, `gca_qsort`, `gca_qpart`, `gca_qselect`, `gca_isortr`, `gca_imerge`,
  `gca_heap_*`, `gca_median3/5`, `gca_bsearch`, `gca_lsearch` (`void *` arrays + comparator
  callbacks over `void *` elements; Rust generics `<T, F: Fn(&T, &T) -> Ordering>`),
  `gca_itr_*` (`size_t **`), the macro-generated `gca_cmp_*` / `gca_search_*` (no RBench
  counterpart; float/double/char* variants).
* `circ_array.h` (`CircBuf` with `void *b` and `const size_t el`, `realloc`, `void *` results;
  Rust `NonNull<u8>`); its private `roundup64` duplicates `gca_roundup64`.

## Prescribed interface
`fn gca_roundup32(mut x: u32) -> u32` etc.: `mut x` is a binding mode, written `x: u32`;
`gca_calc_GCD` → `gca_calc_gcd`.

## Reference contracts (N = 2)
15 obligations: 11 valid, **4 timeouts** (30 s each, ~120 s total). `gca_roundup32`,
`gca_roundup64` **certified** (including `x = 0` → 0 and `x > 2^31` → 0 by unsigned wrap-around:
the C needs no precondition); `gca_calc_GCD` **inconclusive**: A (×2), B and D-entry undecided
within 30 s (three data-dependent loops over 32-bit values, like c-aces' `xgcd`). N = 4 gives
the same timeouts.

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| roundup32: `Return - 1` | accepted (information-preserving) |
| roundup64: input narrowed to 32 bits | **rejected B** |
| roundup64 declares `-> u32` | **rejected A** (prescribed signature) |
| calc_gcd: second operand dropped (`alpha.b = a`) | **undecided** (B times out as in the reference) |

## Findings
* RBench `gca_roundup32(mut x: u32)`: the C relies on unsigned wrap-around (`--x` for `x = 0`,
  `++x` after smearing for `x > 2^31`); a literal Rust port with `x -= 1` panics in debug builds.
  The certified contract pins the wrapping result (0) for these inputs.
* RBench `gca_swapm(a: &mut [u8], b: &mut [u8])` drops `es` (implied by the slice lengths): a
  Rust implementation must decide what to do with unequal lengths; the C swaps exactly `es`
  bytes. `gca_cycle_left(ptr: &mut [u8], n, es, shift)` keeps `n` and `es` redundant with
  `ptr.len()`.
* C (by reading): `gca_lsearch` advances `b++` by one *byte* instead of `es` bytes, so for
  `es > 1` it calls `searchf` on misaligned elements (bug); `gca_cycle_left` with `es == 0`
  declares a zero-length VLA (UB).
* Tool gaps: GNU `__typeof`; `void *` byte arrays (generic element size); no `*` in the DSL
  (`n * es`); VLAs; solver timeouts on bit-level GCD loops.

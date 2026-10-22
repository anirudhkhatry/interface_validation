# morton (CRUST-bench)

Source: CBench/morton (`morton.h`, `morton.c`); prescribed interface: RBench/morton/src/interfaces/morton.rs.

## Slice
All three C functions: `morton(hi, lo)` (bit interleave), `unmortoner(x)` (static helper: compact even bits),
`unmorton(z)` (struct result, calls `unmortoner` twice). The `__BMI2__` intrinsic branches are not compiled.

| C | Rust target | prescribed? |
|---|---|---|
| `unsigned long long morton(unsigned hi, unsigned lo)` | `fn morton(hi: u32, lo: u32) -> u64` | yes |
| `static unsigned unmortoner(unsigned long long x)` | `fn unmortoner(x: u64) -> u32` | yes |
| `struct Morton unmorton(unsigned long long z)` | `fn unmorton(z: u64) -> Morton` | **no — missing from RBench** |

Idioms: scalar identity mappings, struct-by-value result -> Rust struct, caller -> callee call sites (D cuts).

## Validation (N = 2, budget 30 s)
Reference contracts: 14 obligations, all **valid**; all three functions **certified** (loop-free, scalar inputs).

## Findings
* **RBench interface is incomplete, not lossy.** It declares `struct Morton { lo, hi }` but no function returning it:
  the public C API function `unmorton` (declared in `morton.h`) has no Rust counterpart, while the `static` helper
  `unmortoner` is exposed. A scheme restricted to the RBench functions fails check A: `unmorton: no contract proposed`.
  `unmortoner(x: u64) -> u32` itself is faithful (its C result is an `unsigned`; check B/D valid).
* A single-`u32` result for `unmorton` (what one might read into the RBench `unmortoner`) is rejected by D with
  `z = 12297829245034080938` vs `z = 137438953472`: same `hi` (0), different `lo` (4294705151 vs 262144).

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| `unmorton` returns only `Return.hi` as `u32` | rejected by D |
| `unmorton` swaps `lo`/`hi` | **accepted** (bijective re-encoding: intent gap) |
| `morton` arguments swapped | **accepted** (intent gap) |
| `unmortoner` result narrowed to `u16` | rejected by A (prescribed signature) |
| `unmortoner` input narrowed to `u32` | rejected by A (prescribed signature) |

Note: signatures print `u64` as `usize` (same 64-bit unsigned type in the model).
Unsupported constructs: none.

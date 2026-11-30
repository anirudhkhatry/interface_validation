# rhbloom (CRUST-bench) — Robin-hood hash table that upgrades to a Bloom filter (blocked)

Source: `c/rhbloom.c`, `c/rhbloom.h` (11 functions); prescribed interface:
`rust_interface/rhbloom.rs` (`struct RHBloom { count, nbuckets, buckets: Vec<u64>, k, m,
bits: Vec<u8> }` with methods; `mix(key: u64) -> u64` is an associated function).

## Slice (`slice/rhbloom_slice.c`, verbatim + `#define UINT64_C(c) c ## UL` from <stdint.h>)
`rhbloom_mix`, `rhbloom_testadd`, `rhbloom_test` (calls `rhbloom_mix` and `rhbloom_testadd`:
1 data-flow edge `mix → testadd.key`, 1 argument edge), `rhbloom_memsize`, `rhbloom_upgraded`,
`rhbloom_clear`. 6 of 11 functions.

## Excluded
* `rhbloom_new`, `rhbloom_new_with_allocator`: `double p`, `log`/`pow`/`round` (floating point).
* `rhbloom_free`, `rhbloom_grow`, `rhbloom_addkey`, `rhbloom_add`: allocate/free through the
  `malloc`/`free` function pointers stored in the struct and point `buckets`/`bits` to new blocks.

## Prescribed interface (normalisation)
Methods as free functions (`&self` → `rhbloom: &RHBloom`, `&mut self` → `&mut RHBloom`).
Mapping: `RHBloom { count, nbuckets, buckets: VecView(buckets, If(NonNull(buckets), nbuckets, 0)),
k, m, bits: VecView(bits, If(NonNull(bits), m >> 3, 0)) }` — a NULL table is an empty `Vec`; the
allocator function pointers have no Rust counterpart. `m >> 3` is written `If(m == 8, 1, 2)` under
the precondition `m == 8 || m == 16` (no shift in DSL terms); further preconditions: `1 <= k <= 3`
(`k == 0` makes `testadd` loop until `i == SIZE_MAX`), `nbuckets ∈ {1, 2}` when `buckets` is set,
0 otherwise, not both tables set.

## Reference contracts — BLOCKED
35 obligations: 11 valid, **24 unsupported**; all 6 statuses inconclusive. Every function taking
`struct rhbloom *` fails with `CUnsupported: struct field of type void*(*)(size_t)` (the allocator
function pointers in the struct). `rhbloom_mix` itself passes A, B, D (11 valid) but stays
inconclusive because its edge into `rhbloom_testadd` (inside `rhbloom_test`) is unsupported.
(Before adding the `UINT64_C` define, `rhbloom_mix` was unsupported too: "call to unknown function
UINT64_C" — includes are stripped, so <stdint.h> macros must be inlined.)

## Scratch variant (not part of the dataset): the two function-pointer fields deleted
`rhbloom_mix` validated; the 5 struct functions are **rejected by A** ("alpha reads only memory that
D makes valid": `VecView(rhbloom.buckets, 0): logical contents must be valid` for a NULL `buckets`).
The DSL has no empty-sequence term and a `VecView`/`Slice` of length 0 over a NULL pointer is
invalid, so "NULL table → `Vec::new()`" cannot be written (`If(NonNull(p), VecView(p, n), ...)`
has no valid `Vec<u64>` for the else branch). Every reachable C state has at least one NULL table,
so no in-subset domain is left.
The argument-edge check reports an interface issue: `rhbloom_test` (Rust `test(&self)`) passes
its pointer to `rhbloom_testadd` (Rust `testadd(&mut self)`): "the Rust rhbloom_test must pass a
copy" (harmless here: `add = false` writes nothing, D would decide).

## Faults (`reference/faults.json`, decided only where the C is in the subset)
| fault | verdict |
|---|---|
| `mix`: key truncated to 32 bits | rejected by B (natively confirmed) |
| `mix`: result narrowed to `u32` | rejected by A (prescribed signature) |
| `clear`: post-state from `Pre` | rejected by A (structural) |

## Findings
* Interface issue: prescribed `test(&self)` must call `testadd(&mut self, key, false)`: a copy (or
  a separate read-only probe) is required in Rust.
* Interface remark: `memsize` returns `sizeof(struct rhbloom)` (64 bytes with the two allocator
  pointers) plus the table size; `RHBloom` has no allocator fields, so a port computing
  `size_of::<RHBloom>()` (80 bytes with two `Vec`s) changes the observable result.
* Tool gaps: function-pointer struct fields (6 functions); no empty-Vec / NULL → `Vec::new()`
  term in the DSL (5 functions); no shift/division in terms; floating point (2 functions).

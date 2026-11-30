# Simple-Sparsehash (CRUST-bench) — nothing in scope

Source: `c/simple_sparsehash.c` (20 functions); prescribed interface:
`rust_interface/simple_sparsehash.rs` (8 public functions: `sparse_array_init/set/get/free`,
`sparse_dict_init/set/get/free`, plus the structs `SparseBucket`, `SparseArrayGroup`,
`SparseArray`, `SparseDict`).

## Slice
None: no function is both in the modelled subset and has an RBench counterpart.

## Excluded (blocking constructs)
* The in-subset helpers `hash_fnv1a`, `charbit`, `modbit`, `popcount_32`, `position_to_offset`,
  `is_position_occupied`, `set_position` are `static` and have **no RBench counterpart** (the
  RBench file only declares the public API), so there is no prescribed signature to check them
  against.
* `sparse_array_set` / `_sparse_array_group_set`: `realloc` of the group, `memmove` inside a
  `void *` block, element = `size_t` length header + payload stored in one byte block
  (`memcpy(destination, &vlen, sizeof(vlen))`: type punning between `size_t` and bytes).
* `sparse_array_get` / `_sparse_array_group_get`: return an interior `const void *` into the
  group (Rust `Option<&[u8]>` borrowed from `arr`), read the length header as `*(size_t *)`.
* `sparse_array_init`: `struct sparse_array` with `const size_t maximum` initialised by
  `memcpy` from a local struct, calloc'd array of `struct sparse_array_group` (structs with a
  `void *group` field and a `uint32_t bitmap[2]` array field).
* `sparse_dict_*`: `const char *key` strings (Rust `&str`), `struct sparse_bucket` with
  `char *key` / `void *val` fields, rehashing into a newly allocated table, pointers to arrays of
  structs whose pointer fields are not the first struct of the region.
* The Rust types use `String`, `Vec<SparseArrayGroup>` (Vec of structs) and `[u32; BITMAP_SIZE]`
  struct fields: not expressible in the DSL (struct fields must be integers, structs or `Vec` of
  integers).

## Findings
* Interface remark: `sparse_array_get(arr: &SparseArray, ..., outsize: Option<&mut usize>)`
  keeps the C out-parameter as an `Option<&mut usize>` although the returned slice already
  carries its length (redundant but harmless).
* Tool gaps: `realloc`; `void *` struct fields; byte-level type punning (`size_t` header in a
  byte block); arrays of structs with pointer fields; fixed-size array struct fields; strings.

## CBMC back end (wave 3)

Run: `SEMADAPT_CBMC_MEM_MB=6000 PYTHONPATH=. python3 eval/crust_status.py --jobs 1 --out /tmp/w3_7 datasets/Simple-Sparsehash`
(19 s for reference + faults).

**Slice / functions.** No slice: `migration.json` lists the real `c/simple_sparsehash.h` + `c/simple_sparsehash.c`
(`"backend": "cbmc"`, `N = 3`), `"functions": ["sparse_array_init", "sparse_dict_init"]` (2 of the 8 RBench
functions, 20 C functions). No entry points (D on a returned struct pointer is unsupported: "pointers compare only
within one run"). The other 6 RBench functions are still blocked, now by the CBMC harness (below).

**Prescribed interface normalisations** (`reference/contracts.json`, rationale per function)
* `sparse_array_init(element_size: usize, maximum: u32) -> Option<Box<SparseArray>>`, domain `1 <= maximum <= 48`:
  then `MAX_ARR_SIZE = (maximum-1)/48+1 = 1`, so the prescribed `groups: Vec<SparseArrayGroup>` has exactly one
  element. A `Vec` of structs is not expressible (`VecView` needs integer elements) and nested Rust structs are
  emitted out of order by the harness (tool bug, below), so the group's fields are flattened into `SparseArray`:
  `{ maximum, groups_count, groups_elem_size, groups_bitmap: Vec<u32> }` (`[u32; BITMAP_SIZE = 2]` as a 2-element
  Vec). The group's `void *group` storage (`Vec<u8>`) is dropped: NULL after `calloc` (= empty), but neither
  `NonNull` of a `void*` nor `EmptyVec` inside a struct literal translates on CBMC.
* `sparse_dict_init() -> Option<Box<SparseDict>>`: C's `buckets` is **one** `struct sparse_array *` (32 slots, one
  group), RBench has `buckets: Vec<SparseArray>`; normalised to that single array, flattened the same way.
* `Option<Box<T>>` is written `OptionIf(NonNull(Return), Post(..))`: `NullOr(Return, ..)` is equivalent but its CBMC
  translation does not guard the validity side conditions of its body by `Return != NULL` (tool bug: with
  `malloc_may_fail` it reports "Return.bucket_max must be a valid location").

**Reference contracts**: 8 findings valid; `sparse_array_init` **certified**, `sparse_dict_init` **certified**
(no input blocks, the init loop is fully unwound at `--unwind 6`). With `"cbmc": {"malloc_may_fail": true}` the
NULL branch is reachable and A passes, but B then fails on both functions: allocation failure is a
nondeterministic outcome for the same arguments (`Some` in one run, `None` in the other) — expected, so the entry
uses the default (allocations succeed).

**Faults** (`reference/faults.json`): 2 / 4 rejected.
| fault | verdict |
|---|---|
| `sparse_array_init` arguments swapped (`element_size = maximum`, `maximum = element_size as u32`) | REJECTED B |
| `sparse_array_init` bitmap read as 48 words (GROUP_SIZE) instead of 2 (BITMAP_SIZE) | REJECTED A (read outside the group) |
| `sparse_array_init` `groups_elem_size` copied from `maximum` | accepted (functional reinterpretation; no D without entry points) |
| `sparse_dict_init` allocation failure ignored (`Some(..)`) | accepted (allocations never fail by default) |

**Findings**
* **C bug (confirmed natively, ASan heap-buffer-overflow)**: `sparse_array_set` / `sparse_array_get` guard with
  `if (i > arr->maximum) return ...;`, so `i == maximum` passes; for `maximum = 48` (one group) `i = 48` indexes
  `arr->groups[1]`, one past the `calloc`'d group array (`_sparse_array_group_set`, line 101, reads
  `arr->elem_size`). Should be `i >= maximum`. Not reached by the checker: both functions are blocked (below).
  The dictionary is unaffected (probes are masked with `& (bucket_max - 1)`).
* `sparse_array_init(_, 0)`: `(maximum - 1)` wraps (`size_t`), `MAX_ARR_SIZE = SIZE_MAX/48 + 1`, `calloc` of
  ~0xaaaa…c0 bytes: natively NULL (ASan aborts with allocation-size-too-big); a Rust port computing
  `(maximum as usize - 1)` panics in debug builds. The reference domain excludes 0.
* Interface: RBench `SparseDict.buckets: Vec<SparseArray>` does not match the C (one sparse array); `SparseBucket`
  stores `key: String` *and* `klen`, `val: Vec<u8>` *and* `vlen` (redundant lengths).

**Remaining blockers**
* `sparse_array_set/get/free`, `sparse_dict_set/get/free`: `struct sparse_array_group` has a `void *group` field
  → "CBMC harness: struct field … of type void*" (input generation supports only integer / struct / pointer-to-
  integer-or-struct fields); `sparse_array_set` / `sparse_dict_set` / `_get` also take `const void *` values,
  which `Slice` cannot view (needs a pointer to integers). The payload is a `size_t` length header + bytes in
  one `void *` block (type punning).
* Vec of structs (`groups`, `buckets`) not expressible; fixed-size array fields only as `Vec`.

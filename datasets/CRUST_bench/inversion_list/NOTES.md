# inversion_list (CRUST-bench) — integer interval sets

Source: `c/inversion-list.c`, `c/inversion-list.h`, `c/inversion-list.inc`; prescribed
interface `rust_interface/inversion_list.rs`.

**Slice** (`slice/il_slice.c`, verbatim + `//@ requires`): `struct _InversionList`
(flexible array member `unsigned int couples[]`), the global `_counter` (only read, by
`assert`s), `inversion_list_capacity`, `inversion_list_support`, `_in_list`,
`inversion_list_equal`, `inversion_list_not_equal`. 5 of ~47 C functions; 6 argument edges
(`equal` passes `set1`/`set2` to `support` and `_in_list`; `not_equal` to `equal`), call
depth 3.

**Excluded**
* `inversion_list_create` / `clone` / `complement` / `_union` / `_intersection` /
  `_difference` / `symmetric_difference`: `malloc(sizeof(InversionList) + n *
  sizeof(unsigned int))` (struct with a flexible array: the front end models `couples[]` as
  a separate pointed-to block, so the allocation size and layout would be wrong), `qsort`,
  `memcpy`; `union` / `intersection` / `difference` are variadic (`...`).
* `inversion_list_member`, `less`, `less_equal`, `greater*`: `bsearch` with a callback
  (`_search`) that writes the mutable globals `_sign`, `_strict`, `_found`,
  `_compare_func`.
* `inversion_list_to_string` (strings, `realloc` via `_get_buffer`, `sprintf`),
  `inversion_list_init` / `finish` (writes `_counter`, `atexit`, static local), iterators
  (`malloc`, RBench iterators borrow `&'a InversionList`).

**Prescribed interface** (normalised): `capacity(&self) -> u32`, `support(&self) -> u32`,
`equal(&self, other: &Self) -> bool` as free functions. The RBench struct is
`InversionList { capacity: u32, support: u32, intervals: Vec<(u32, u32)> }`; the DSL cannot
build a `Vec<(u32, u32)>` from the flat C array `couples[0..size]` (no pairing term), so the
reference uses `intervals: Vec<u32>` (the flat bounds, `VecView(couples, size)`).
`_in_list` and `not_equal` have no RBench counterpart; their signatures are chosen here.

**Idioms**: struct with a trailing array → struct with a `Vec`; boolean C results →
`bool`; helpers that receive the caller's pointer parameters unchanged (argument edges).

## Reference contracts (N = 3)
35 obligations, all valid (17 s). `capacity`, `not_equal` **certified**; `support`,
`_in_list`, `equal` **validated** (`_in_list` A and B are proved for all sizes with the
proposed loop invariant `Pre(Slice(set1.couples, i)) == Pre(Slice(set2.couples, i))`;
`equal`'s D-entry and the D-cuts in `equal` remain bounded: "propagation: a call that can
reach pointer cells in memory").
`_in_list` requires `set1->size <= set2->size` (otherwise it reads past `set2`'s bounds;
it is only called after the sizes are compared) and has the obligations
`Return != 0 <=> Pre(set1.couples[0:size1]) == Pre(set2.couples[0:size1])`.

## Faults
| fault | verdict |
|---|---|
| equal: polarity inverted | **accepted** (intent gap) |
| capacity: Rust `capacity` filled from `support` (copy-paste) | rejected by B |
| equal: last bound dropped (`VecView(couples, size - 1)`) | rejected by A (`size = 0` makes `size - 1` wrap: invalid read) |
| equal: intervals built over `capacity` instead of `size` | rejected by A (reads beyond the valid bounds) |

## Findings
* C `inversion_list_equal` ignores `capacity`; a Rust `equal` / `PartialEq` derived over the
  prescribed struct would compare it. The contract pins `equal` to the C meaning (B checks it
  is realisable); `#[derive(PartialEq)]` would not be faithful.
* RBench stores intervals as `(u32, u32)` pairs; C stores flat bounds `couples[0..size]`
  (`size` is always even: `create` adds 2 per interval, `complement` changes it by 0 or ±2),
  so the pair representation is adequate; it is only not expressible in the DSL (no term pairs
  a flat array), hence the flattened `Vec<u32>` in the reference.
* By inspection (outside the slice): `inversion_list_complement` of an empty set reads
  `set->couples[0]` and `set->couples[set->size - 1]` with `size == 0` (out-of-bounds reads,
  index `SIZE_MAX`).
* `inversion_list_disjoint` is implemented as `not_equal` (C bug: disjointness is not
  inequality); out of the slice only because RBench `is_disjoint` would then be required to
  mean `!=`.
* `_in_list` loops with an `unsigned int` index against a `size_t` bound (wraps for sizes
  ≥ 2^32).
* Tool: the flexible array member is modelled as a pointer field (fine for reads; wrong for
  `sizeof` / allocation, which is why constructors are excluded); B counterexample replay
  fails in the harness (`'CPtr' object has no attribute 'signed'`).

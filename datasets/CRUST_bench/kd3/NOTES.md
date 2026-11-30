# kd3 (CRUST-bench) — k-d tree iterator (integer part only)

Source: `c/kdtree.c`, `c/kdtree.h`; prescribed interface `rust_interface/kdtree.rs`.

**Slice** (`slice/kd3_slice.c`, verbatim + `//@ requires`): `kdtree_iterator` (struct with a
`size_t *data` pointer field), `kdtree_iterator_get_next`, `kdtree_iterator_rewind`,
`_iterator_reset`, `_iterator_push`. 4 of 26 C functions; no calls between them (no edges).

**Excluded**
* Everything on `kdtree`, `tree_node`, `data_point`, `space`, `boundaries` (22 functions):
  `double` fields/parameters (`x, y, z, split, min, max`), `kdtree **` / `kdtree_iterator **`
  (pointers to pointers: `kdtree_build`, `kdtree_delete`, `kdtree_search*`,
  `kdtree_iterator_delete`), recursive tree pointers, `qsort` with function-pointer
  comparators (`_build_kdtree`, `kdtree_iterator_sort`: taking the address of `cmp_*`).
  The RBench side uses `Rc<RefCell<TreeNode>>` and `f64`, outside the DSL.
* `_iterator_new` (`malloc` of the iterator and of its 50-element buffer, returned by
  pointer; RBench `fn new() -> Self`): not attempted (time budget).
* `_iterator_push`'s growth path (`realloc`, and `assert(KDTREE_ITERATOR_GROWTH_RATIO > 1.0)`,
  a float constant): excluded by the precondition `size < capacity` (push into a non-full
  iterator only).

**Prescribed interface**: `KDTreeIterator { data: Vec<usize>, capacity, size, current }`;
methods `get_next(&mut self) -> Option<usize>`, `rewind(&mut self)`, `reset(&mut self)`,
`push(&mut self, value: usize)` written as free functions with the receiver `iter` first.
`rewind` / private `fn`s are used as prescribed even though not `pub`.

**Idioms**: struct with an owned buffer (`size_t *data` + `size` + `capacity`) → struct with
a `Vec` field (`VecView(data, size, capacity)` inside a struct literal); in-band sentinel
(`KDTREE_END = SIZE_MAX`) → `Option`; `&mut self` mutation → `Post(KDTreeIterator {...})`.

## Reference contracts (N = 3)
20 obligations, all valid (2 s); all 4 functions **certified** (unbounded proofs: single-run
invariants for A, sequential product for B and D).
`get_next`: `beta_ret = If(Pre(current) == Pre(size), None, Some(Return))` — decided by the
iterator state, not by comparing `Return` with `KDTREE_END`, because `SIZE_MAX` can also be
a stored value.

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| get_next: in-band sentinel kept (`None` iff `Return == SIZE_MAX`) | **accepted** (a Rust `get_next` that returns `None` for a stored `SIZE_MAX` but still advances is realisable and loses no observation; intent gap) |
| get_next: `current` mapped from `size` (copy-paste) | rejected by B |
| push: expected iterator from `Pre` | rejected by A (post-state correspondence) |
| push: pushed value missing from the Rust Vec (post length `size - 1`) | rejected by D |

## Findings
* Interface adequate for the iterator; the C sentinel `KDTREE_END` is ambiguous with a stored
  index `SIZE_MAX` (harmless in practice: stored values are point indices), the Rust `Option`
  removes the ambiguity.
* `_iterator_push` (C) dereferences the result of `realloc` without a NULL check.
* Tool: native replay of the B / D counterexamples fails in the harness
  (`AttributeError: 'CPtr' object has no attribute 'signed'`, struct with a pointer field),
  so they are "not replayed".

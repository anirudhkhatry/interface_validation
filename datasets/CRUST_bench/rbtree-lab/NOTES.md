# rbtree-lab (CRUST-bench) — red-black tree with a sentinel node (out of scope)

Source: `CBench/rbtree-lab/src/rbtree.{c,h}` (copied to `c/`; `pratice/` and `test/` not copied: not part of
the library and no RBench counterpart); prescribed interface: `RBench/rbtree_lab/src/interfaces/rbtree.rs`.
15 C functions in `rbtree.c`.

**Nothing in scope; no slice.** `node_t` is self-referential (`struct node_t *parent, *left, *right`) and
`rbtree` holds `node_t *root, *nil`. Probe (scratch project, `int rbtree_is_empty(const rbtree *t) { return
t->root == t->nil; }`): every C obligation `unsupported: struct field of type struct node_t*`. Every library
function takes an `rbtree *` (and most a `node_t *`), so all 15 are blocked by the same construct;
`new_rbtree`/`rbtree_insert` additionally return pointers (pointer-valued observations cannot be compared),
`rbtree_to_array`/`subtree_to_array` recurse over the tree with a `size_t *count` out-parameter.

Prescribed interface: `Rc<RefCell<Node>>` nodes, `Option<NodeRef>` for NIL, `Color` enum — none expressible in
the DSL (no `Rc`/`RefCell`, no enums, node identity is the result of `rbtree_find`/`min`/`max`).

## Findings
* Tool gap (blocking): self-referential struct pointers (15/15 functions); node identity as a result.
* Interface (by reading): C uses a shared sentinel `nil` node: `rbtree_transplant` writes `v->parent` with
  `v == nil`, and `rbtree_delete_fixup` then reads `x->parent` with `x == nil` (CLRS idiom). RBench maps NIL to
  `None`, which has no `parent`; the prescribed `delete_fixup(&mut self, x: Option<NodeRef>)` therefore lacks the
  parent the C passes implicitly through the sentinel — a faithful Rust erase must pass it separately (interface
  under-specified for the `x == NIL` case).
* C (by reading): `rbtree_to_array` always returns 0 and keeps the number of keys written in a local (`cnt`),
  so a C caller cannot learn how many entries of `arr` are valid unless it knows the tree size; RBench's
  `to_array(&self, n) -> Vec<Key>` carries the length (the Rust result is strictly more informative). The `TODO`
  comments in `rbtree.c` are leftovers: all functions are implemented.

## CBMC back end (wave 3)

### Slice / functions
None checkable (no `migration.json` / contracts). cfront now parses `rbtree.{h,c}` (15 functions, none
unsupported), but:
* **Rust side**: every prescribed function takes `&self` / `&mut self` of `RBTree { root: Option<NodeRef> }`
  with `NodeRef = Rc<RefCell<Node>>` and `Node { left, right, parent: Option<NodeRef>, color: Color, key }`:
  a recursive type. `types` cannot declare it (a struct may not mention itself: "unknown type 'Node'"), and
  there are no `Rc` / `RefCell` types nor a term for a tree's value (an in-order key sequence, say) — so not
  even `to_array(&self, n) -> Vec<Key>` or `rbtree_find(&self, key) -> Option<NodeRef>` has an `alpha`.
  `Color` itself is now expressible (`enum Color { Red, Black }`, `EnumOf`).
* **C side**: a probe (`/tmp`, contract `rbtree_min` with an artificial `bool` view) shows the CBMC harness
  cannot generate the inputs: "struct field x.t[0].root[0].parent of type void*" — cfront types the
  self-referential `struct node_t *` fields as `void *`, and the harness does not build linked structures.

### Findings
None new (the sentinel-`nil` / `delete_fixup(x: Option<NodeRef>)` remark and `rbtree_to_array` always
returning 0 stand, by reading).

### Remaining blockers
Recursive Rust types / `Rc<RefCell<_>>`; tree-valued abstraction terms; harness inputs for self-referential
structs (15/15 functions).

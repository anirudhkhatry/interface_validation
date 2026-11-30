# bostree (CRUST-bench) — nothing in scope

Source: `c/bostree.c`, `c/bostree.h` (18 functions); prescribed interface
`rust_interface/bostree.rs`. No slice, no contracts.

**Why nothing is in scope**
* `BOSNode` holds `void *key`, `void *data` (void* struct fields) and three self-referential
  pointers (`left_child_node`, `right_child_node`, `parent_node`); `BOSTree` holds a
  `BOSNode *` and two function pointers. The front end rejects every function on them:
  `bostree_node_count` → `struct field of type struct _BOSNode*`, `bostree_rank` →
  `struct field of type void*` (probed).
* RBench uses `Option<Rc<RefCell<BOSNode>>>`, `Weak`, `String` keys and `fn(&str, &str) -> i32`
  comparators: shared ownership and strings have no DSL counterpart.
* `bostree_insert` / `remove` / rotations: `malloc` / `free` of nodes, tree surgery through
  parent pointers; `bostree_print`: I/O.
* `_imax` (integer only) is `static` with no RBench counterpart.

## Findings (by inspection)
* `bostree_node_count` returns `left_child_count + right_child_count + 1` of the root in
  `unsigned int`; RBench `-> u32` agrees.
* RBench changes the key type from `void *` (opaque, user comparator) to `String`: a narrowing
  of the C API (C trees with non-string keys have no Rust counterpart).
* Tool gaps: `void *` and self-referential struct pointer fields, `Rc<RefCell<_>>`, `String`.

## CBMC back end (wave 3)

### Slice / functions
`migration.json` sources: the unchanged `c/bostree.h`, `c/bostree.c`, and `wrap/bostree_build.c` (one translation
unit). A harness cannot generate `BOSTree` / `BOSNode` inputs (function-pointer fields, `void *` key/data,
self-referential node pointers typed `void *` by the front end), so each wrapper **builds** the tree with the real
API — `bostree_new(cmp, NULL)` and `bostree_insert` of `keys[0..2)` — and then calls the function under check.
Keys are integer tokens in the `void *key`, compared strcmp-style. A node argument is the index `which` of the key
whose insertion created it; a returned node is reported by its key. The tree always holds **2 keys**: with a
symbolic key count (0..N) every harness timed out (120 s, N = 3) or ran out of memory (N = 2); with exactly 3 keys
(which reach the AVL rotations) A still ran out of memory at 6 GB; 2 keys are decided in seconds.
`"backend": "cbmc"`, `N = 3`, `"cbmc": {"unwind": 8, "proofs": false}`. Checked: `bostree_node_count`, `select`,
`lookup`, `rank`, `next_node`, `previous_node` (6 of 18 C functions; `bostree_new` / `insert` run inside every
wrapper but are not checked against their own contracts).

### Prescribed interface normalisations
* `&self` (a tree of `Rc<RefCell<BOSNode>>` with `String` keys and an `fn(&str, &str) -> i32` comparator) ->
  `self_: &Vec<i64>`: the **ordered multiset of keys** (`Sorted(VecView(keys, 2))`), i.e. the abstract value of an
  order-statistic tree; the shape (which depends on insertion order) is not part of it. A struct `BOSTree { keys }`
  around the Sorted view is a CBMC-harness gap ("a mset value where a seq is expected").
* `String` keys -> `i64` tokens; `&Rc<RefCell<BOSNode>>` / returned nodes -> the node's key (`Option<i64>`),
  with `requires` distinct keys where a node is an argument (rank / next / previous).
* Obligations state the order-statistic meaning: `node_count == 2`; `select(i)` is `Some` iff `i < 2` and returns
  the i-th smallest key; `lookup` finds exactly the present keys; `rank` = number of smaller keys; `next` /
  `previous` = the neighbour in key order (`Some` iff one exists).
* Not checked: `insert` / `remove` / `destroy` / weak-ref functions (tree surgery and `free`: their post-state is a
  tree), `print` (I/O), static helpers.

### Reference contracts
| function | A | B | status |
|---|---|---|---|
| all 6 | **pass** (UB-free, all obligations hold, unwinding assertions hold) | timeout (CBMC out of memory at 6 GB, two trees) | inconclusive |
24 obligations: 18 valid, 6 timeouts (1749 s with faults). B would check that the result depends only on the key
multiset, not on the insertion order (shape).

### Faults
| fault | verdict |
|---|---|
| select: tree size off by one (`Sorted(VecView(keys, 3))`) | REJECTED A |
| next_node: nodes identified by key without distinct keys | REJECTED A (obligation fails on equal keys) |
| lookup: tree storage not required to be valid | REJECTED A |
| rank: Rust rank 1-based (`beta = Return + 1`) | accepted (information-preserving; B / D undecided) |
3 / 4 rejected.

### Findings
* No C counterexample within the bound (2-key trees, all 6 functions; the rotations are not reached).
* **Documentation inconsistency (header and RBench)**: the comparator is documented as "positive if the second
  argument is larger than the first", but `bostree_insert` / `lookup` go left on `cmp(key, node->key) < 0`;
  under the documented convention larger keys go left, in-order traversal is *descending* and `select(0)` returns
  the largest key, contradicting "Select(i) finds the i'th smallest element". The code is ascending only for a
  strcmp-like comparator (negative if the first is smaller), which the wrappers use. RBench copies the wrong doc
  onto `BOSTreeCmpFunction`.
* Interface: RBench narrows `void *` keys / data to `String` / `Option<String>` (C trees with other key types have
  no Rust counterpart); `BOSTree` has no `node_count` field, it is the root's `left + right + 1` (C `unsigned`,
  RBench `u32`: agrees).

### Remaining blockers / tool gaps
* CBMC resources on heap-built trees: symbolic key counts and 3-node trees (AVL rotations) run out of memory /
  time; B (two trees) runs out of memory even for 2 keys.
* Inputs with function-pointer fields, `void *` fields and self-referential struct pointers (typed `void *` by the
  front end); `Rc<RefCell<_>>` / `Weak`; sequences of structs; `Sorted(..)` inside a struct field.

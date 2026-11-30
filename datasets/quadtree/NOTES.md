# quadtree (CRUST-bench) — point quadtree (nothing in scope)

Source: CBench/quadtree/src/{point,bounds,node,quadtree}.c + quadtree.h (24 functions);
prescribed interface: RBench/quadtree/src/interfaces/quadtree.rs.

## Slice
None. `c/` and `rust_interface/` hold the sources; there is no `migration.json`.

## Excluded (all functions)
* Every struct has or reaches `double` fields: `quadtree_point_t { double x, y; }`,
  `quadtree_bounds_t { quadtree_point_t *nw, *se; double width, height; }`, and every API function takes
  or returns a `double` (coordinates) or one of these structs. `parse_c` skips all functions of
  `node.c` / `quadtree.c` (`type double (line 14)`), except the empty `elision_`.
* Even the integer-only predicates `quadtree_node_isleaf/isempty/ispointer` (NULL tests on fields)
  are out of reach: `quadtree_node_t` holds pointers to structs that themselves hold pointers
  (`struct quadtree_node *ne`, `quadtree_bounds_t *bounds`: pointer-to-struct-with-pointer-fields,
  recursive types) and a `void *key` field; Rust maps them to `Option<Box<..>>` trees with a generic `T`.
* `quadtree_walk` / `quadtree_node_free` / `quadtree_node_reset`: callbacks over node pointers,
  recursion over the tree; `key_free` function-pointer field in `quadtree_t`.

## Findings (interface, by inspection)
* RBench signatures lose information or change meaning: `node_contains_`, `get_quadrant_`, `find_`,
  `split_node_`, `insert_` return `()` although the C returns an `int` status / a node / a point;
  `quadtree_insert(&self, ..) -> bool` cannot update `length` (C increments `tree->length`) and
  collapses the C status 0/1/2 (fail / insert / replace) to a bool; `quadtree_bounds_extend(&self, ..)`
  cannot mutate the bounds it is meant to extend; `quadtree_search(&self, ..) -> &mut Option<..>` returns
  a mutable reference from a shared borrow (does not type-check as safe Rust).
* Tool gaps: floating point (all functions); recursive pointer structs; `void *` struct fields.

## CBMC back end (wave 3)

### Slice / functions
`migration.json` lists the real sources (`c/quadtree.h`, `point.c`, `bounds.c`, `node.c`,
`quadtree.c`; no slice), `"backend": "cbmc"`, `N = 3`, and 6 functions with a contract:
`elision_`, `quadtree_point_new`, `quadtree_point_free`, `quadtree_bounds_new`,
`quadtree_bounds_extend`, `quadtree_bounds_free`. CBMC compiles a harness for all 24 C functions
(`eval/cbmc_diff_parse.md`), but:

* the CBMC back end takes its function table from `cfront.parse_c`, which rejects every function
  touching `double` (`type double (line 14)`: the point struct) — 23 / 24 functions, including the
  five point/bounds functions above (`unknown function quadtree_point_new` …);
* the only function cfront accepts, `elision_(void *key)`, gets no harness: "inputs of type void*
  are not generated yet" (inconclusive).

### Prescribed interface normalisations
* Methods → free functions with the receiver as first parameter (`&self` → `point: &QuadtreePoint`
  / `bounds: &QuadtreeBounds`); associated constructors (`quadtree_point_new`,
  `quadtree_bounds_new`) → free functions.
* `elision_<T>(key: Option<Box<T>>)`: the signature parser has no generics (`expected '(' but found
  '<'`); monomorphised to `T = ()` (`fn elision_(key: Option<Box<()>>)`, `alpha = NullOr(key, ())`),
  since the C never reads `key`.
* `quadtree_point_t *` / `quadtree_bounds_t *` fields → `Option<Box<QuadtreePoint>>` via `NullOr`.
* Node / tree functions (`QuadtreeNode<T>`, `Quadtree<T>`): recursive `Option<Box<Self>>` structs
  (`parse_struct_decls` rejects them), generics, `void *key`, function pointers (`key_free`,
  `quadtree_walk` callbacks) — no contract.

### Reference contracts (`reference/contracts.json`)
| function | contract | status |
|---|---|---|
| `elision_` | `NullOr(key, ())`, `beta = ()` | **inconclusive** (A non-vacuity / reads, B, D: `void*` inputs not generated) |
| `quadtree_point_new` | `beta = Post(QuadtreePoint { x: Return.x, y: Return.y })` | not run (`double`) |
| `quadtree_point_free` | `ValidRegion(point, 1)`, `beta = ()` | not run |
| `quadtree_bounds_new` | `beta = Post(QuadtreeBounds { nw: NullOr(Return.nw, ..), se: .., width, height })` | not run |
| `quadtree_bounds_extend` | prescribed `&self`: no `beta_post` possible although the C writes all four fields | not run — expected to be refuted (C writes through a shared borrow): an interface defect of the prescribed signature, see below |
| `quadtree_bounds_free` | three `ValidRegion`s, `beta = ()` | not run |

Obligations: 1 valid (A type check), 4 unsupported (elision_), the rest not generated.

### Faults (`reference/faults.json`, 4)
point_new coordinates swapped / read from the pre-state, bounds_new width and height swapped,
bounds_extend drops `nw`. `eval/crust_status.py` prints "4/4 rejected" **by `parse` only** (the
reference's own `unknown function` problems are inherited by every fault set and counted as a
rejection). **Genuinely rejected: 0 / 4 (not run).**

### Findings (by inspection; unchanged from the first pass)
* Interface: `quadtree_bounds_extend(&self, ..)` cannot express the C mutation of the bounds;
  `quadtree_insert(&self, ..) -> bool` cannot update `length` and collapses status 0/1/2;
  `quadtree_search(&self, ..) -> &mut Option<..>`; several helpers return `()` where the C returns a
  status / node / point.
* C: `quadtree_node_with_bounds` leaks the node when `quadtree_bounds_new` fails (returns NULL
  without freeing `node`); `quadtree_bounds_new` does not check the two `quadtree_point_new`
  results.

### Remaining blockers
`double` in cfront's function table (23 / 24); `void *` harness inputs (1 / 24); recursive
`Option<Box<Self>>` structs, generics, function-pointer fields on the Rust side (the 17 node / tree functions with an RBench counterpart; `reset_node_` has none).

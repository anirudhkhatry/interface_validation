# blt (CRUST-bench) — crit-bit trees (`blt`, `cbt`) and a benchmark helper — NOTHING CHECKABLE

Source: `c/blt.c`, `c/blt.h`, `c/cbt.c`, `c/cbt.h`, `c/bm.c`; prescribed interface:
`rust_interface/{blt,cbt,bm}.rs`.

**Slice**: none that the front end accepts (0 of ~67 C functions). The attempt is kept in
`attempt/` (not `reference/`, so it is not part of the dataset runs):
`attempt/slice/blt_slice.c` (verbatim `cbt_size`, `blt_empty` + their structs),
`attempt/migration.json`, `attempt/reference/contracts.json` (Rust structs reduced to their
integer fields: `Cbt { count, len }`, `Blt { empty }`; `blt_empty` returns `Return != 0` as
`bool`).

Result of the attempt (`PYTHONPATH=. python3 eval/...` on `datasets/blt/attempt`):
- `cbt_size(cbt_t cbt) { return cbt->count; }`: A fails to type-check `*cbt` ("Deref of non-pointer
  (or void*)"): `cbt_t` is `typedef struct cbt_s *cbt_t;` written *before* `struct cbt_s` is
  defined (the header's opaque-handle idiom), and the front end resolves such a typedef as an
  opaque pointer even though the struct is defined later in the same unit. With the typedef moved
  after the definition (scratch copy, not kept), it is `unsupported: struct field of type
  struct cbt_node_s*`.
- `blt_empty(BLT *blt) { return blt->empty; }`: `unsupported: struct field of type struct
  blt_node_s*` (also bit-fields `unsigned int byte:32, mask:8, ...` and a struct-array field
  `struct blt_node_s root[1]`).

**Excluded (why)**
| construct | functions |
|---|---|
| struct memory with pointer-to-struct fields (`cbt_node_ptr root`, `struct cbt_leaf_s *first`, `struct blt_node_s *kid`) | every `cbt_*` and `blt_*` function, including the trivial accessors `cbt_size`, `cbt_first`, `cbt_last`, `cbt_next`, `cbt_get`, `cbt_put`, `cbt_key`, `blt_empty` |
| function-pointer fields assigned from C functions (`res->cmp = cmp_u`, "taking address of C functions") | `cbt_new`, `cbt_new_u`, `cbt_new_enc` |
| NUL-terminated string keys (`char *key`, `strcmp`, `strdup`, `strlen`; Rust `&str`) | `blt_get/set/setp/put/put_if_absent/delete/ceil/floor/allprefixed`, `cbt_at/has/get_at/put_at/remove/insert*`, `getcrit`, `cmp`, `getlen`, `dup` |
| `void *data` payloads (Rust `Box<dyn Any>`) | `blt_put*`, `cbt_put*`, `cbt_get*`, `cbt_remove*` |
| GNU nested functions (`void free_node(...)` inside `blt_clear`, also `blt_overhead`, `blt_size`, `blt_forall`) — pycparser cannot parse them | `blt_clear`, `blt_overhead`, `blt_size`, `blt_forall` |
| bit-fields, pointer arithmetic on node pairs (`p->kid + 1`) | `follow`, `blt_firstlast`, `blt_next/prev`, `confident_get` |
| I/O, time, `getline`, `realloc`, `random` | `bm_init`, `bm_report`, `bm_read_keys`, `blt_dump` |

`to_mask` and `testbit` (pure integer helpers) are in the subset but have **no Rust counterpart**
in RBench, so there is nothing to check them against.

## Findings
- Interface observations (unchecked): RBench `blt_empty(&self) -> bool` for a C `int` flag; the
  Rust `Blt { root: Box<BltNode>, empty: i32 }` keeps `empty` as `i32` but also models the root as a
  `BltNode` enum (internal/leaf) where C overlays both with pointer-tag tricks (`is_internal` bit
  aliasing the key pointer's low bit) — not a 1:1 data mapping.
- Tool gaps: pointer-to-struct fields in struct memory (whole project), opaque-handle typedef
  declared before the struct definition, GNU nested functions, bit-fields, strings.

## CBMC back end (wave 3)

Run: `SEMADAPT_CBMC_MEM_MB=6000 PYTHONPATH=. python3 eval/crust_status.py --jobs 1 --out /tmp/w3_3 datasets/blt`
(23 s for reference + faults). The old `attempt/` (z3 front end) is kept unchanged.

**Slice / functions.** `blt.h` and `blt.c` contain GNU nested functions (`blt_forall` in the header,
`blt_clear`, `blt_overhead`, `blt_size`, `blt_allprefixed`): neither `goto-cc` nor pycparser parse
them, and every `blt_*` file includes `blt.h`, so the `blt` half is out. `cbt.c` has two nested
functions too (`cbt_put_at`, `cbt_overhead`): `slice/cbt_slice.c` is `c/cbt.c` verbatim with exactly
these two functions removed (`diff c/cbt.c slice/cbt_slice.c` shows only that). Sources:
`wrap/cfront_shim.h`, `slice/cbt_slice.c` (which includes the real `cbt.h`); `N = 3`. The shim is seen
only by cfront (`#ifndef __CPROVER__`): cfront blanks `#include`s and resolves the handle typedef
`typedef struct cbt_s *cbt_t;` at its first use, which is inside `struct cbt_s` itself (the callback
fields take a `cbt_t`), as `void *`, so every `cbt->field` failed to type-check. The shim turns `cbt_t`
/ `cbt_it` into macros for `struct cbt_s *` / `struct cbt_leaf_s *` for cfront only.

**Prescribed interface normalisations.**
* `Cbt` reduced to `Cbt { count: i32, first: Option<CbtLeaf>, last: Option<CbtLeaf>, len: i32 }`
  (dropped: `root: Option<Box<CbtNode>>` — a recursive tree; the four `Option<Box<dyn Fn>>`
  callbacks); `CbtLeaf` reduced to `{ crit: i16, key: String }` (dropped `data: Box<dyn Any>`, the
  `prev`/`next` `Rc`/`Weak` links).
* methods: `&self` → an explicit `cbt: &Cbt` parameter; `cbt_key(&self, leaf)` → `cbt_key(leaf: &CbtLeaf)`
  (C takes only the leaf); `cbt_it` (NULL = off the end) → `Option<CbtLeaf>`.
* `Option` of a nullable pointer written `If(NonNull(p), Some(..), None)` instead of `NullOr(p, ..)`:
  on the CBMC back end `NullOr(p, e)` does not guard the validity side conditions of `e` by `p != NULL`
  (with `NullOr`, A reported "Return.first.crit must be a valid location" on `cbt_new`, whose `first` is
  NULL; the `If` form is accepted) — a translator bug, see the report.

**Reference contracts** (7 functions): `cbt_new`, `cbt_new_u`, `cbt_new_enc` **certified** (A, B,
loops fully unwound; they establish `count = 0`, `first = last = None`, `len` = the argument / 0);
`cbt_size`, `cbt_first`, `cbt_last`, `cbt_key` **inconclusive** (unsupported: the CBMC harness cannot
generate a `struct cbt_s` / `struct cbt_leaf_s` input — "struct field x.cbt[0].root[0].left of type
void*", "x.it[0].data of type void*"). Obligations: 16 valid, 12 unsupported.

**Faults** (`reference/faults.json`, 3/4 rejected):

| fault | verdict |
|---|---|
| `cbt_new_u`: key length argument dropped (`alpha.len = 0`) | REJECTED B |
| `cbt_new_u`: key length narrowed to `i16` | REJECTED A (prescribed signature) |
| `cbt_new`: first leaf always `Some` (NULL test dropped) | REJECTED A (β reads `Return.first.crit` through NULL) |
| `cbt_new_enc`: `len` reported as `count + 1` | accepted (constant on every execution: an off-by-one in a result, invisible without D) |

**Findings.**
* No C bug in the checked constructors. By reading: `cbt_new*` do not check `malloc` (NULL deref on
  allocation failure); `getcrit` loops `for (bit = 7; !(c >> bit); bit--)` on a *signed* `char c`, so
  for a byte with the top bit set `c` is negative and `c >> bit` is implementation-defined (works on gcc).
* Interface: RBench models leaves as `Rc<RefCell<CbtLeaf>>` with `Weak` back links, the C as raw
  `prev`/`next` pointers; `cbt_put_at(&mut self, data, key) -> CbtLeaf` returns a leaf *by value*, which
  cannot alias the tree's leaf the way the C `cbt_it` does (a later `cbt_put(it, data)` on the copy does
  not update the tree).

**Remaining blockers (CBMC back end).**
| construct | functions |
|---|---|
| GNU nested functions (goto-cc and pycparser) | `blt.h` → all 30+ `blt_*` functions; `cbt_put_at`, `cbt_overhead` |
| struct inputs with `void *` fields / self-referential struct pointers (cfront types `struct cbt_node_s *left` inside its own definition as `void *`) — harness cannot generate the input | `cbt_size`, `cbt_first`, `cbt_last`, `cbt_next`, `cbt_get`, `cbt_put`, `cbt_key`, `cbt_at`, `cbt_has`, `cbt_get_at`, `cbt_remove*`, `cbt_insert*`, `cbt_delete` |
| recursive trees / `Rc<RefCell<..>>` / `Box<dyn Any>` on the Rust side (no recursive or opaque types in the DSL) | every tree-reading function |
| function-pointer parameters (`cbt_forall`, `cbt_forall_at`, `cbt_remove_all_with`, `cbt_put_with`) | 4 |

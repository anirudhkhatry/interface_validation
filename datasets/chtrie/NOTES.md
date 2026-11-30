# chtrie (CRUST-bench) — hashed trie (nothing in scope)

Source: CBench/chtrie/src/chtrie.{h,c} (4 functions); prescribed interface:
RBench/chtrie/src/interfaces/chtrie.rs. No slice, no contracts.

## Blocking constructs (every function)
| function | C | Rust (prescribed) | blocker |
|---|---|---|---|
| `chtrie_alloc(n, m)` | two `calloc`s, `errno`, returns `chtrie *` | `Chtrie::new(n, m) -> Option<Self>` | `struct chtrie_edge **etab` (pointer to pointers) stored in a fresh struct; mutable global `errno` |
| `chtrie_walk(tr, from, sym, creat)` | walks a bucket chain `tr->etab[h]`, `malloc`s an edge, pops `*--tr->idxptr` | `walk(&mut self, ...) -> i32` / `chtrie_walk(&mut Chtrie, ...)` | pointer to pointers, linked list traversal through heap nodes, two pointer fields (`idxpool`, `idxptr`) into the same block |
| `chtrie_del(tr, from, sym)` | unlinks and `free`s an edge | `del(&mut self, ...)` | same |
| `chtrie_free(tr)` | frees all chains | `free(&mut self)` | same |

Rust side: `Vec<Option<Box<ChtrieEdge>>>`, `VecDeque<i32>` (no DSL counterpart for boxed lists
or `VecDeque`); `idxptr` becomes an `i32` index into `idxpool`.

## Findings (by reading)
* **C bug** in `chtrie_del`: when the deleted edge is the head of its bucket chain (`q == NULL`)
  it does `tr->etab[h] = NULL` instead of `tr->etab[h] = p->next`, dropping (and leaking) every
  other edge hashed to the same bucket; a later `chtrie_walk` no longer finds those children.
* `chtrie_walk` computes `h = (unsigned long)from * tr->alphsz + sym` with `from`/`sym`
  unchecked: a negative `sym` or `from` converts to a huge unsigned value (still reduced
  `% ecap`, so no out-of-bounds index, but different keys may collide silently).
* `chtrie_alloc` with `n == 1`: `ecap = 0`, `calloc(0, ...)`, and `chtrie_walk` then computes
  `h %= 0` (division by zero) — UB for a one-node trie.
* Tool gaps: pointers to pointers, linked heap structures, `errno`.

## CBMC back end (wave 3)

### Slice / functions
No `migration.json`, no contracts: still nothing expressible. The C itself is no longer the
obstacle — cfront accepts all 4 functions (`chtrie_alloc`, `chtrie_walk`, `chtrie_del`,
`chtrie_free`; `chtrie_edge **etab` is typed) and the CBMC parse probe (`eval/cbmc_diff_parse.md`)
compiles a harness for all 4. The blocker is the prescribed Rust side:

| Rust type (prescribed) | DSL status |
|---|---|
| `struct ChtrieEdge { next: Option<Box<ChtrieEdge>>, .. }` | recursive struct: `parse_struct_decls` rejects the declaration (`unknown type 'ChtrieEdge'`); the CBMC translator also has no C shape for recursive Rust structs (`translate.cname` reserves them as a gap) |
| `etab: Vec<Option<Box<ChtrieEdge>>>` | sequences of non-integer elements: `Slice`/`VecView` translate only integer elements (`TranslationGap: Slice over struct`) and there is no term mapping a bucket array of linked chains to a `Vec` of boxed lists (no recursion / fold in the contract language) |
| `idxpool: VecDeque<i32>` | `unknown type 'VecDeque'` |

Every function takes or returns `Chtrie` (`new(n, m) -> Option<Self>`, `walk/del/free(&mut self)`
and the free functions `chtrie_walk/chtrie_del(trie: &mut Chtrie, ..)`), so 0 / 4 functions have
a contract. A projection onto the scalar fields only would be lossy and is (correctly) refuted by
check B, so it is not a reference contract.

### Prescribed interface normalisations
None (no contract).

### Reference contracts / Faults
None.

### Findings (confirmed natively, `native/`)
* **`chtrie_del` drops a bucket chain** — `native/del_head.c`: `chtrie_alloc(10, 4)` (ecap 12),
  `walk(0,0,creat)` → node 1, `walk(3,0,creat)` → node 2 (both hash to bucket 0; the second is the
  chain head), `chtrie_del(3, 0)` sets `etab[0] = NULL` instead of `p->next`. Afterwards
  `walk(0,0,0)` returns **-1 instead of 1**, and LeakSanitizer reports the 24-byte edge as leaked
  (`gcc -fsanitize=address,undefined`; output `a=1 b=2 after del(3,0): walk(0,0)=-1 (expected 1)`).
* **`chtrie_alloc(1, m)` then `chtrie_walk`** — `native/one_node.c`: `ecap = 0`, `h %= tr->ecap`
  is a division by zero (UBSan: `chtrie.c:49:4: runtime error: division by zero`). The header
  documents `n` as "at most n nodes" with n regulated to ≥ 1, so `n = 1` is a legal argument.
* (by reading, unchanged) negative `from` / `sym` convert to huge `unsigned long` keys.

### Remaining blockers
Recursive Rust structs (`Option<Box<Self>>`), `Vec` of non-integer elements, `VecDeque`, and no
abstraction function from a C linked chain to a Rust list (4 / 4 functions).

# fslib (CRUST-bench) — bit set over a heap word array

Source: CBench/fslib/src/bitset.{h,c}; prescribed interface: RBench/fslib/src/interfaces/bitset.rs
(`struct BitSet { words: Vec<word_t> }` with methods). fslib is a finite-state-transducer library
(~25 C files, ~100 functions); only the bit set is inside the modelled subset.

## Slice (`slice/fslib_slice.c`, verbatim + `//@ requires`)
`bindex`, `boffset`, `bitset_set`, `bitset_clear`, `bitset_get`, `bitset_clear_all`,
`bitset_set_all`, `bitset_union`, `bitset_intersect`, `bitset_toggle_all` (10 functions; the
three single-bit operations call `bindex` / `boffset`, no data-flow edges between entry points).
`struct _bitset { word_t *words; int n_words; }` is a struct in memory with a pointer field: the
words are the block `bitset->words` (`VecView((*bitset).words, (*bitset).n_words as usize)`).

| C | Rust (prescribed) | mapping |
|---|---|---|
| `struct _bitset *` (read) / (written) | `&BitSet` / `&mut BitSet` (methods written as free functions, `self` named after the C parameter) | `BitSet { words: VecView((*p).words, (*p).n_words as usize) }`, post: `Post(...)` |
| `int b` (bit index) | `b: usize` | `requires b >= 0`, `alpha = b as usize` |
| `int bitset_get` (0/1) | `-> bool` | `Return != 0` |
| `bitset_union(a, b)` | `union(&mut self, other: &BitSet)` | C `b` is Rust `other`; `assert(a->n_words == b->n_words)` is a precondition |
| `struct _bitset *bitset_toggle_all(bitset)` (in place, returns `bitset`) | `toggle_all(&self) -> Self` | `beta_ret = Post(BitSet { ... })` |

## Excluded
* `bitset_create` (two `malloc`s, struct pointer returned; Rust `new(nbits) -> Self`), `bitset_remove` (`free`).
* Everything else in fslib: `fst.c`, `compile.c`, `compose.c`, `shortest.c`, `trim.c`, `match.c`
  (`float` weights `weight_t`, `qsort` with function pointers, nested heap arrays `fst->states[s].arcs`),
  `hash.c` / `heap.c` / `queue.c` (`void *` items copied with `memcpy` of run-time size, chained
  nodes = pointers to pointers / linked lists, Rust generics `Heap<T>` / `HashMap`), `symt.c`
  (strings), `print.c` / `draw.c` (I/O), `sr.c` (float, function-pointer struct fields),
  `iter.c` (`struct _fst_iter` holds pointers to a bitset and a queue: nested pointer fields).

## Prescribed interface, normalisation
Methods → free functions (`fn set(bitset: &mut BitSet, b: usize)` ...); `word_t` = `u32`.
**Precondition gap**: "bit b lies inside the words" is `b / 32 < n_words`; the annotation / DSL
language has no `*` or `/`, so it is written as the disjunction
`(b < 32 && n_words >= 1) || (b < 64 && n_words >= 2) || (b < 96 && n_words >= 3)`, exact for
`n_words <= 3` = the bound N = 3 (a proof beyond the bound would need the general form).

## Reference contracts (N = 3)
56 obligations, all **valid** (14 s). Certified: `boffset`, `bitset_set`, `bitset_clear`,
`bitset_get`; validated: `bindex`, `bitset_clear_all`, `bitset_set_all`, `bitset_union`,
`bitset_intersect`, `bitset_toggle_all` (loops over the words, bounded).

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| get: polarity inverted (`Return == 0`) | accepted (information-preserving) |
| union: `other` mapped from `a` (copy-paste) | **rejected B** |
| set: post-state from `Pre` | **rejected A** |
| set_all: Vec drops the last word | accepted — the dropped word is always `~0` after `set_all`, so nothing observable is lost (correct under the method; an intent gap) |
| union: both Vecs drop the last word | **rejected D** |

## Findings
* **C undefined behaviour (not reported by the tool)**: `bitset_set` / `bitset_clear` /
  `bitset_get` compute `1 << boffset(b)` on a signed `int`; for `b % 32 == 31` this is
  `1 << 31`, undefined in C11 (6.5.7p4). Confirmed natively with UBSan
  (`runtime error: left shift of 1 by 31 places cannot be represented in type 'int'`). The
  interpreter does not check shift UB (tool gap), so all three contracts pass. Fix: `1u << ...`.
* **Interface**: `toggle_all(&self) -> Self` cannot mutate, but the C toggles the set in place
  (and returns the same pointer). The mapping is adequate (the returned value carries the
  toggled words) but a C caller relying on the in-place effect (e.g. ignoring the result) changes
  behaviour under the Rust signature — not caught, because D compares only what the outside world
  observes through β.
* Tool gaps: no `*` / `/` in predicates; no shift-UB detection.

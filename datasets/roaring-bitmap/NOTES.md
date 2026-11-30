# roaring-bitmap (CRUST-bench) — roaring bitmap of 16-bit items (`rset_t`)

Source: `CBench/roaring-bitmap/rset.{c,h}` (copied to `c/`); prescribed interface:
`RBench/roaring_bitmap/src/interfaces/rset.rs` (copied to `rust_interface/`). 35 C functions in `rset.c`.

## Slice (`slice/rset_slice.c`, verbatim except `INLINE`/`NOINLINE` defined empty)
13 functions: the public `rset_cardinality`, `rset_length`, `rset_contains`, `rset_truncate`, `rset_fill` and
their static helpers `rset_is_empty`, `rset_is_full`, `rset_is_bitset`, `rset_is_array`, `rset_is_inverted_array`,
`rset_length_for`, `rset_contains_array` (binary search loop), `rset_contains_bitset`. The original macros expand to
`__attribute__((always_inline/noinline))`, which pycparser rejects; defining them empty does not change the
semantics. `rset_t { uint16_t *buffer; unsigned size; }` is passed by pointer: the struct's pointer field points to
a block of its own (`set->buffer`, `size + 1` cells: the cardinality word, then the items). One data-flow edge:
`rset_cardinality -> rset_length_for.cardinality` (in `rset_length`), identity on both sides.

## Excluded
| C function(s) | blocking constructs |
|---|---|
| `rset_import`, `rset_new`, `rset_copy`, `rset_free` | `malloc` of the struct + buffer, `memcpy` from a `void *` buffer, pointer-valued results |
| `rset_grow_to`, `rset_grow`, `rset_add*`, `rset_convert_*` | `realloc`, `memmove`, `calloc` of 4096 cells (beyond any bound) |
| `rset_equals`, `rset_copy_to` | `memcmp`/`memcpy` on `uint16_t` regions (`memcmp on non-byte regions`), `realloc` |
| `rset_export` | returns `const void *` (the internal buffer) |
| `rset_invert*`, `rset_intersection*`, `naive/sse_intersection` | SSE intrinsics, `restrict`, loops over 4096 cells, `realloc` |

## Prescribed interface (normalised)
`impl RSet` methods written as free functions: `&self` → `set: &RSet`, `&mut self` → `set: &mut RSet`.
`struct RSet { buffer: Vec<u16>, size: usize }` mirrors `rset_t`: `buffer = VecView(set->buffer, set->size + 1)`
(the whole allocation, cardinality word included), `size = set->size as usize`. `cardinality`/`length` return
`usize` (C `unsigned`, widened). The helpers have no RBench counterpart; they get signatures of the same shape
(`fn rset_is_empty(set: &RSet) -> bool`, `fn rset_length_for(cardinality: u32) -> u32`, ...).

## Idioms
Struct with a heap-buffer pointer field → Rust struct with a `Vec`; three run-time representations selected by
the cardinality word (sorted array / bitset / inverted array) plus the special encodings "full" (`buffer[0] == 0`)
and "empty" (`buffer[0] == 2 && buffer[1] == 0xFFFF`); binary search; `&mut self` mutators returning a status.

## Reference contracts (N = 4)
81 obligations: 80 valid, 1 unchecked. Statuses: 4 certified (`rset_is_bitset`, `rset_length`, `rset_truncate`,
`rset_fill`), 8 validated, 1 **inconclusive** (`rset_contains_bitset`). Preconditions:
* all: `ValidRegion(set, 1) && size >= 1 && size <= 4096 && ValidRegion(buffer, size + 1)` (`rset_import` never
  creates `size = 0`; `rset_is_empty` reads `buffer[1]`);
* `rset_contains`/`rset_contains_array`: the representation invariant `c == 0 || (c == 2 && buffer[1] == 65535) ||
  (c <= 4096 && c <= size) || (c > 61440 && 65536 - c <= size) || size >= 4096` (`c = buffer[0]`): the array part
  must fit the allocation (dropping it is fault 0);
* `rset_contains_bitset`: `size >= 4096` (a bitset occupies 4096 words). No input with a 4097-cell buffer fits
  N = 4, so the bitset representation is never explored: `rset_contains_bitset` is inconclusive and the bitset
  branch of `rset_contains` is unreached within the bound.
Frames: read-only queries `Frame(Slice(buffer, size + 1))`; `truncate`/`fill` `FrameOutside(buffer, 2)`.

## Faults
| fault | verdict |
|---|---|
| `contains`: representation invariant dropped from `requires` | rejected by A (UB: out-of-bounds read; `buffer = [4,3,2,3], size = 3`) |
| `cardinality`: Rust buffer holds only the cardinality word | rejected by B (empty `[2, 65535]` vs `[2, 0]`, cardinality 0 vs 2) |
| `truncate`: post-state from `Pre` | rejected by A (beta.post does not read Post) |
| `cardinality`: result through `u16` (full 65536 → 0) | rejected by D (full vs empty) and C (edge into `rset_length_for`) |

4/4 rejected. Native replay of these witnesses failed in the harness (`AttributeError: 'CPtr' object has no
attribute 'signed'`: inputs that are structs with pointer fields are not supported by the replay harness).

## Findings
* Prescribed interface adequate for the sliced queries, with one caveat: RBench's `RSet { buffer: Vec<u16>, size }`
  keeps both the Vec's length and a separate `size`; nothing ties `buffer.len() == size + 1` in Rust, so the
  invariant the C relies on (and that `requires` states) becomes a Rust-side invariant the type does not enforce.
* C: the representation invariant is not checked anywhere — `rset_contains` on a buffer whose cardinality word
  exceeds the allocation reads out of bounds (fault 0's witness); `rset_import` copies an arbitrary external
  buffer without validating it, so imported data can reach this path.
* C (by reading): `rset_import(buffer, length)` uses the byte length as the item capacity (`size = length`, capped
  at 4096; `1 + size` cells), so it over-allocates about 2x; the `memcpy` of `length` bytes stays in bounds only
  because a valid export is at most `2 + 8192` bytes and the cap gives `4097` cells (8194 bytes). An import with
  `length > 8194` would overflow — the RBench `import(buffer: &[u8], length: usize)` keeps a redundant `length`
  next to the slice's own length.
* Tool gaps: `memcmp`/`memcpy` on non-byte regions (`rset_equals`, `rset_copy_to`), `realloc` (8 functions),
  representations that need > N cells (bitset: 4097 cells); replay harness and pointer-field structs.

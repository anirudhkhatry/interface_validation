# SimpleXML (CRUST-bench) — XML parser over a `void *` vector; only the vector is in scope (as a typed variant)

Source: `CBench/SimpleXML/{simple_vector,simple_xml}.{c,h}` (`c/`); prescribed interface:
`RBench/SimpleXML/src/interfaces/{simple_vector,simple_xml}.rs` (`rust_interface/`).

**Slice** (`slice/simple_vector_long.c`) — **a typed variant, not verbatim**: the element type `void *` is replaced
by `long` (`void **_data` → `long *_data`, `void *elem` → `long elem`, `return NULL` → `return 0`). The vector only
stores, moves, returns and `==`-compares elements, so behaviour is preserved; the checker has no pointer-to-pointer
support. Also: the `static` helper `vector_validated(v)` (a bare `assert`) is inlined as `assert(v != NULL)` and the
`&& "message"` string literals are removed from the `assert`s (the front end rejects string literals; a literal is
always true). 12 of 15 vector functions: `vector_size`, `vector_get_element_at`, `vector_insert_at_index`,
`vector_remove_element_at_index`, `vector_push_back/front`, `vector_pop_back/front`, `vector_top_back/front`,
`vector_index_of_with_start`, `vector_index_of`. Total C functions in the project: 26.

Domain (`requires`): object invariant `0 <= _size <= _capacity`, `_data` valid for `_capacity` cells, and the C's
index `assert`s. The insert/push functions additionally require `_size < _capacity`: the growth branch
(`_size == _capacity`) stores a new `calloc` block into `v->_data`, which the checker does not model.

**Excluded**: `vector_create` (`malloc` + `calloc`; Rust `new(capacity)` takes a capacity the C ignores — always 8),
`vector_release` (free), the whole of `simple_xml.c` (strings, `strdup`/`strlen`, enums used as table indices,
`XMLElement` with `char *` fields and parent/children pointers, `Vector *` stacks of `void *`).

**Prescribed interface** (normalised): `Vector<T>` with `T = i64` (the variant's `long`), methods written as free
functions with the receiver first (`&self` → `v: &Vector`, `&mut self` → `v: &mut Vector`); `Option<&T>` results
written `Option<i64>` (element by value). `struct Vector { capacity: usize, size: usize, data: Vec<i64> }`,
`data = VecView(_data, _size)` (the live elements).

## Reference contracts (N = 3)
61 obligations: 54 valid, 7 counterexamples (7 s); 8 falsified, 2 certified, 2 validated.
6 functions **falsified by A — real C bugs** (out-of-bounds accesses admitted by the object invariant):
* `vector_insert_at_index` / `push_back` / `push_front`: after `v->_size++` the shift loop starts at
  `i = v->_size` and writes `v->_data[_size]`, i.e. `_data[_capacity]` when the vector had `_capacity - 1`
  elements (witness `_capacity = 1, _size = 0`). **Natively confirmed with ASan on the original `void *` code**:
  the 8th `vector_push_back` after `vector_create` (capacity 8) is a heap-buffer-overflow WRITE.
* `vector_remove_element_at_index` / `pop_back` / `pop_front`: the shift loop reads `v->_data[i + 1]` up to
  `i = _size - 1`, i.e. `_data[_size]` — out of bounds when `_size == _capacity` (through the public API this state
  is reached only after the overflowing insert above).
`vector_size`, `vector_get_element_at` **falsified by E** — a **tool false positive**: the call
`vector_get_element_at(v, vector_size(v) - 1)` in `vector_top_back` is treated as a flow of buffer `v` from
`vector_size` (a non-`const` pointer parameter is assumed to be filled by the callee) into `vector_get_element_at`,
and `vector_size`'s `beta = Return` does not carry `v`; but `vector_size` provably does not write `v`
(`Frame(*v)` obligation valid). `vector_top_back`, `vector_top_front` **certified**; `vector_index_of_with_start`,
`vector_index_of` **validated**.
Once the A failures are fixed (e.g. domain `_size < _capacity - 1`), D also reports the removal functions: they
leave a stale copy of `_data[_size]` in the cell just past the new size; the contract (correctly) represents only
`_data[0:_size]`, but D observes the whole `_data` region — observation granularity, not a contract error (there
is no way to observe only a prefix of a region).
Native replay of the checker's witnesses is unavailable (harness error `'CPtr' object has no attribute 'signed'`
on a struct with a pointer field — tool bug).

## Faults
| fault | verdict |
|---|---|
| `get_element_at`: data Vec one element short | rejected by B |
| `index_of_with_start`: `start` ignored | rejected by B |
| `top_back`: emptiness test dropped (`Some(Return)` always) | **accepted** — the C returns `NULL`/0 both for an empty vector and for a stored `NULL` element, so `ret` cannot tell them apart (C API ambiguity) |
| `vector_size`: Rust `size` filled from `_capacity` | **accepted** — the size is still recoverable as `data.len()` (information-preserving) |

(Every fault run repeats the reference's 6 A and 1 E failures.)

## Findings
* **C bugs**: off-by-one heap overflow in `vector_insert_at_index` (write) and out-of-bounds read in
  `vector_remove_element_at_index` (above).
* **Interface**: RBench `Vector::new(capacity)` takes a capacity while `vector_create` ignores its argument and
  always uses 8; `insert_at_index`/`push_*` drop the C status (always 1 — harmless); `pop_*` return `Option<T>` while
  the C asserts non-empty; the header declares `vector_create()` but the C defines `vector_create(Vector *v)`.
  `XMLElement.parent: ()` drops the parent pointer.
* **Tool gaps**: `void **` (pointer to pointer), string literals in `assert`, pointer-field retargeting
  (`v->_data = calloc(...)`), E false positive for non-`const` pointer parameters that are only read, no
  prefix-of-region observations, native-replay harness crash on structs with pointer fields.

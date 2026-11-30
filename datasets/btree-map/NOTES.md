# btree-map (CRUST-bench) — binary search tree keyed by a byte-sum hash

Source: `CBench/btree-map/src/btree.c` (`c/`); prescribed interface: `RBench/btree_map/src/interfaces/btree.rs`
(`rust_interface/`).

**Slice**: `min_size`, `calc_key_hash` (2 of 18 C functions).
* `slice/btree_slice.c` — verbatim excerpt.
* `slice/btree_slice_u8key.c` — **the checked variant** (used by `migration.json`): identical except
  `calc_key_hash(void* key, …)` → `calc_key_hash(uint8_t* key, …)`. The body's first statement is
  `uint8_t* byte_key = (uint8_t*) key;`, so behaviour is unchanged; the checker models `void *` parameters only
  as opaque callback contexts. On the verbatim slice the reference contract fails A
  ("VecView needs a pointer to integers: VecView(key, key_len)") — a tool gap, not a contract error.

**Excluded**
* `new_btree`, `new_node`, `add_node`, `add_entry`, `find_value`, `find_entry`, `delete_node`, `remove_entry`,
  `list_node_entries`, `list_entries`, `get_node_count`, `get_entry_count`, `free_node`: `node_t` holds
  `node_t *` children and a `value_t` with a heap pointer (pointer-linked structures in heap memory, recursion);
  on the Rust side `Arc<Node>` / `Option<Arc<Node>>` / `&self` methods. `void *` key/value parameters everywhere.
* `free_tree`, `free_entry_list`: `T **` parameters. `btree_malloc` / `btree_free`: generic allocator wrappers
  (Rust `fn btree_malloc<T: Any>(_: usize) -> T` has no data meaning).

**Prescribed interface**: `fn min_size(a: usize, b: usize) -> usize`,
`fn calc_key_hash(key: &Vec<u8>, key_len: usize) -> u32` — used unchanged.

**Idioms**: `void *` + length → `&Vec<u8>` (`VecView(key, key_len)`), with the length also passed separately
(redundant on the Rust side); wrapping `uint32_t` arithmetic with `% UINT32_MAX` (not `2^32`).

## Reference contracts (N = 11, so that keys longer than `BTREE_KEY_SIZE` are explored)
10 obligations, all valid (5 s); both functions **certified** (the hash loop is proved for every length).

## Faults
| fault | verdict |
|---|---|
| key Vec one byte short (`VecView(key, key_len - 1)`) | rejected by A (alpha reads outside D: `key_len = 0`) |
| key truncated to 10 bytes in alpha (as `new_node` does before hashing, but `calc_key_hash` hashes all bytes) | rejected by B at N = 11 (accepted at N ≤ 10: bound-dependent) |
| redundant `key_len` argument passed as `0` | **accepted** (the Vec carries the length: information-preserving) |
| `min_size` returns the larger value | rejected by D (natively confirmed) |

## Findings
* **Interface**: `find_entry` returns a pointer *into* the tree in C (`value_t *`, callers may write through it);
  the Rust `Option<Value>` is a copy (`Value: Clone`) — mutations through the result are lost. `add_entry` /
  `find_entry` / `remove_entry` take a `key_len` next to a `Vec<u8>` (redundant; if they disagree the Rust
  behaviour is unspecified). Not checkable here (tree structure out of scope).
* **C bugs seen while reading (not checkable, outside the subset)**: `add_node` on a duplicate key and
  `delete_node` (two-children case) `memcpy` the new value into the *old* value buffer, which was allocated with
  the old length → heap overflow when the new value is longer; `delete_node` frees nodes without their value
  buffer (leak); `find_value` compares only the query's `key_len` bytes (prefix match).
* **Tool gaps**: `void *` data parameters (modelled only as opaque contexts); a bare integer literal as an alpha
  term (`"key_len": "0"`) crashes check B with "cannot compare LitV with LitV" (`0 as usize` works) — tool bug.

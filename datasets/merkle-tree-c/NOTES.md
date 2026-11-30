# merkle-tree-c (CRUST-bench) — Merkle tree over 32-byte nodes; one function in scope

Source: CBench/merkle-tree-c (`merkle_tree.h`, `dev-deps/blake2b.h`, copied to `c/`); prescribed interface:
RBench/merkle_tree_c/src/interfaces/{merkle_tree.rs, blake2b.rs} (`rust_interface/`).

## Slice (`slice/merkle_slice.h`, verbatim + `//@ requires`)
`cbmt_node_copy` — 1 of 40 C functions (21 in `merkle_tree.h`, 19 in `blake2b.h`). Default configuration
(`CBMT_NODE_I32` undefined, `CBMT_NODE_SIZE 32`). No edges. N = 32 (the node is 32 bytes; with N = 2 the
precondition admits no in-bound execution and the status is `inconclusive`).

`slice/merkle_cmp_blocked.h` holds the three comparators that were attempted and are blocked (below); it is not
in `sources`.

## Excluded
| C | blocking construct |
|---|---|
| `cbmt_uint32_reverse_cmp`, `cbmt_node_cmp`, `cbmt_node_pair_reverse_cmp` (prescribed `fn(left: &u32, right: &u32) -> i32`, `&CbmtNode`, `&CbmtNodePair`) | qsort-style `const void*` parameters: the C front end parses them, but the DSL cannot dereference a `void*` in alpha (`Deref of non-pointer (or void*): *void_left`, check A) and has no typed view cast |
| `cbmt_universal_swap`, `cbmt_simple_bubble_sort` | `void*` arithmetic, `memcpy` through `void*`, 128-byte local buffer, `cbmt_cmp_fn` callback over `void*`; RBench makes the sort generic (`<T>`) |
| `cbmt_buffer_init`, `cbmt_queue_*` (6) | `void *data` struct field (out of subset); RBench `CbmtBuffer<'a> { data: &'a mut [u8] }` (borrowed slice in a struct) |
| `cbmt_leaves_init`, `cbmt_indices_init` | store caller pointers into structs; RBench takes ownership (`Vec<CbmtNode>`, `Vec<u32>`) — an aliasing/ownership change |
| `cbmt_tree_root` | returns a struct whose inline array is modelled as a pointer (see Findings) to a local; `memset`; address of a local struct |
| `cbmt_tree_build_proof`, `cbmt_proof_root`, `cbmt_proof_verify`, `cbmt_build_merkle_root/tree/proof` | `cbmt_node_merge_fn` callbacks returning structs, `void*` buffers, local arrays of structs, queues |
| blake2b (19) | `blake2b_param` read as bytes (`(const uint8_t *)(P)`, type punning), `memcpy` into scalars, static 2-D `sigma` table, `const char*` global `DEFAULT_PERSONAL`, `volatile` function pointer in `secure_zero_memory`; RBench `Option<&[u8]>` keys |

## Prescribed interface (normalised)
`fn cbmt_node_copy(dest: &mut CbmtNode, src: &CbmtNode)` with `CbmtNode { bytes: [u8; CBMT_NODE_SIZE] }` is written
`fn cbmt_node_copy(dest: &mut [u8], src: &[u8])`: DSL struct fields must be integers or structs (no array fields), and
a one-field wrapper around a fixed array is its byte slice; the length is in alpha (`SliceMut((*dest).bytes, 32)`).

## Idioms
Struct holding a fixed-size array -> Rust newtype over `[u8; N]`; `memcpy` copy; out-parameter through `&mut`.

## Reference contracts (N = 32)
5 obligations, all **valid** (incl. `Frame(src bytes)`); **certified** (loop-free).

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| RBench node size: only 4 of 32 bytes mapped | rejected by D (bytes 4..31 change but are not represented) |
| destination from `Pre` | rejected by A (post-state) |
| source slice one byte short | rejected by B |
| `dest` / `src` swapped | rejected by A (beta.post of `dest` then describes `src`'s memory) |

## Findings
* **Interface problem**: RBench fixes `CBMT_NODE_SIZE = 4` (the C *test* configuration `CBMT_NODE_I32`), while the
  default C build uses 32-byte nodes; under the RBench size the copy of a default C node is lossy (fault 1,
  rejected by D). And in the 4-byte configuration C's `cbmt_node_cmp` compares nodes as native `int32_t`
  (`*((int32_t *)left->bytes)`, little-endian, signed subtraction that can overflow), not byte-wise: a Rust
  implementation of `cbmt_node_cmp(&CbmtNode, &CbmtNode)` must pick one of the two behaviours.
* C: `cbmt_uint32_reverse_cmp` / `cbmt_node_pair_reverse_cmp` return `right - left` computed in `uint32_t` and
  converted to `int`: for differences `>= 2^31` the sign is wrong (e.g. `left = 0, right = 2^31 + 1` sorts as
  "less"), so the bubble sort is not a correct reverse sort over all `u32` (from reading; not checkable, see
  void* gap).
* Tool gaps: (1) `void*` parameters cannot be read in contracts (3 comparators here); (2) an inline array struct
  field (`uint8_t bytes[32]`) is modelled as a pointer field — fine for this copy, but a struct returned by value
  (`cbmt_tree_root`) would then carry a pointer to a local (not attempted); (3) the native replay harness crashes on that field
  (`AttributeError: 'CPtr' object has no attribute 'signed'`), so the B/D counterexamples of the faults are
  "not replayed"; (4) `void*` struct fields, `void*` arithmetic, generics.

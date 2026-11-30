# rect_pack_h (CRUST-bench) — rectangle packing with a binary tree

Source: `c/rect_pack.h` (header-only, `RECT_PACK_H_IMPL`); prescribed interface:
`rust_interface/rect_pack.rs`.

**Slice** (`slice/rect_pack_slice.h`, verbatim): `empty_rect_r` with `struct rect_out_info`.
1 of 12 C functions.

**Excluded**
- `create_bnode_empty`, `create_bnode`: tried first; `malloc` of the self-referential
  `struct bnode` (fields `bnode* right, *down`) → `CUnsupported: heap block used as struct bnode*
  (only integers, structs of integers and pointers to them)` (4 unsupported obligations).
  `create_bnode_empty` has no Rust counterpart; `BinNode::new` returns a value with
  `Option<Box<BinNode>>` fields (not expressible).
- `destroy_bnode`, `find_bin_tree`, `split_bin_tree`, `grow_right`, `grow_down`, `grow_bin_tree`,
  `pack_bin_tree`: recursive walks of a malloc'd tree through pointer fields (only the first struct
  of a region has pointer fields modelled), results `Option<&BinNode>`; `pack_bin_tree` takes
  `pack_ctx*` holding a `rect_r*` array.
- `compare_rect_r_max_side`: `const void*` cast to `rect_r*` (qsort comparator), no Rust
  counterpart. `rect_pack` (`RectPacker::pack`): `qsort` with a callback over a struct array.

**Prescribed interface**: `impl Default for RectOutInfo { fn default() -> Self }`, written as the
free function `fn default() -> RectOutInfo`; the struct `RectOutInfo { x: i32, y: i32,
packed: bool, page: i32 }` is declared in `types` exactly as in RBench.

**Idioms**: C "constructor" returning a designated-initialiser struct → `Default`; C `bool`
field → Rust `bool` (`Return.packed != 0`).

## Reference contracts (N = 2)
5 obligations, all valid; `empty_rect_r` **certified**.

## Faults
| fault | result |
|---|---|
| `packed` polarity inverted | **accepted** (no inputs: any fixed value is "realizable"; intent gap) |
| `packed` passed unconverted (u8 where bool expected) | rejected by A (type check) |
| `RectOutInfo` declared without `packed` | **accepted** (tool gap: struct definitions are not part of `fixed_interfaces`) |

## Findings
- **C bug**: `create_bnode_empty` dereferences the `malloc` result before `create_bnode` checks it
  for NULL (`n->right = n->down = NULL;` then `if(!n)`), so the NULL check is dead. Not checkable
  here (the heap struct is unsupported, and the tool assumes allocation succeeds).
- **Tool gap**: `fixed_interfaces` fixes signatures only; the prescribed *struct definitions*
  (field names/types of `RectOutInfo`) come from the contract's `types` and are not compared with
  RBench, so a contract that silently drops a field of the prescribed struct is accepted.
- For a nullary function, B and D are trivial; only typing constrains the mapping.

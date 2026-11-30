# hamta (CRUST-bench) — hash array mapped trie

Source: `CBench/hamta/lib/hamta.c`, `include/hamta.h` (copied to `c/`); prescribed interface:
`RBench/hamta/src/interfaces/hamta.rs` (copied to `rust_interface/`). 20 C functions.

## Slice (`slice/hamta_slice.c`, verbatim + `//@ requires`)
`hamt_fnv1_hash`, `hamt_get_symbol`. The 64-bit branch of the `#if UINTPTR_MAX > 0xffffffff` is kept
(`CHUNK_SIZE 6`, the 64-bit FNV constants — the values RBench declares); `UINTPTR_MAX` is inlined because
includes are stripped. No calls between them (no edges).

## Excluded
| C function(s) | blocking constructs |
|---|---|
| `hamt_int_hash`, `hamt_str_hash`, `hamt_int_equals`, `hamt_str_equals` | `void *` keys read as `char`/`int` (type punning), `strcmp`, NUL-terminated strings; Rust signatures generic (`&T`) |
| `get_children_pointer`, `is_leaf` | pointer ↔ `int` casts with a tag bit in the low bit |
| `hamt_node_search/insert/remove/destroy/print` | `union hamt_node_`, tagged pointers, recursion over heap nodes, callbacks on `void *`, `printf` |
| `new_hamt`, `hamt_size`, `hamt_set`, `hamt_search`, `hamt_remove`, `hamt_destroy`, `hamt_print` | `hamt_t` holds `union hamt_node_ *` and function pointers; Rust `Hamt<T, U>` generic with `Box`/`Vec` of enum nodes |

## Prescribed interface
`fn hamt_fnv1_hash(key: &[u8]) -> u32` (C: `void *key, size_t len`), `fn hamt_get_symbol(hash: u32, lvl: i32) -> i32`.

## Reference contracts (N = 4)
6 obligations: 5 valid, 1 counterexample. `hamt_get_symbol` **certified** (`requires lvl >= 0 && lvl <= 5`).
`hamt_fnv1_hash` **falsified by a DSL gap**: `alpha.key = Slice(key, len) as &[u8]` is rejected by A
(`Slice needs a pointer to integers`) because `key` is `void *`; the C reads it through `(char*) key`, but the DSL
cannot cast a `void *` parameter to a byte pointer. Structural failure, not a C counterexample.

## Faults (only `hamt_get_symbol` changes; the `hamt_fnv1_hash` structural failure appears in every run)
| fault | verdict |
|---|---|
| precondition admits `lvl = 6` (`hash << 36`) | **accepted** — shift UB is not modelled (see Findings) |
| `hash` narrowed to `u16` in the signature | rejected by A (prescribed signature) |
| result as 1-based index (`Return + 1`) | **accepted** (information-preserving) |
| `hash` passed through a byte (`hash as u8 as u32`) | rejected by B (`hash = 16384` vs `0` at `lvl = 2`); native replay not possible: the slice does not link standalone (`assert` without `<assert.h>`) |

## Findings
* C quirk: on 64-bit, `FNV_BASE`/`FNV_PRIME` are 64-bit constants assigned to/multiplied into an `unsigned int`:
  the hash uses `0x84222325` and `0x1b3` (the low 32 bits), not the FNV-32 constants `2166136261`/`16777619`, so
  `hamt_fnv1_hash` is not FNV-1. The bytes are read as (signed) `char`, so bytes >= 0x80 are sign-extended before
  the XOR; a Rust `&[u8]` port must reproduce `as i8 as u32`. Neither is visible in the RBench signature.
* C UB at the boundary: `hamt_get_symbol` shifts a 32-bit value by `lvl * 6`, undefined for `lvl >= 6`.
  The library stays inside the domain only indirectly: `hamt_node_insert` stops (assert) once `lvl * 6 > 32`,
  so the trie never gets deeper than level 5 and `hamt_node_search`/`hamt_node_remove` (which recurse without a
  check) never call it with `lvl = 6`. The checker does not model shift UB, so the first fault is accepted.
* Tool gaps: `void *` buffer parameters in the DSL (1 function here); shift-amount UB not checked; a constant in
  alpha (e.g. `"lvl": "0"` or `"0 as i32"`) fails B with `evaluation failed: cannot compare LitV with LitV`;
  native replay fails to link when the slice uses `assert` (includes are stripped).

# dict (CRUST-bench) — nothing in scope

Source: `c/dict.c` (17 functions); prescribed interface: `rust_interface/dict.rs`.

## Slice
None.

## Excluded (blocking constructs)
* The public lookup functions `dict_get`, `dict_remove`, `dict_has` are **variadic**
  (`dict_t *dict, ...`, key read with `va_arg` by type tag): unsupported.
* `struct dict` holds function-pointer fields (`dict_key_attr_t.copy/free/hash/cmpr`,
  `dict_alloc_t.malloc/free`): every function reading a `dict_t *` fails with
  `CUnsupported: struct field of type int(*)(const void*, const void*)` — checked on
  `dict_len` (a loop summing `dict->list[i].size`, otherwise in the subset).
* Buckets are an array of `dict_list_t` (structs with pointer fields `head`/`tail`; only the
  first struct of a region has its pointer fields modelled) holding a doubly linked list of
  `dict_elem_t` with a flexible array member `char key[]`.
* `dict_create` / `dict_new` / `dict_deserialize`: struct-by-value argument with function
  pointers, allocation through the stored `malloc` pointer; `dict_serialize` / `dict_key`:
  byte buffers built with `memcpy` of mixed types; `dict_reshape`: rehashing into a new table.
* Rust side: `DictType` is a Rust `enum`, `Option<fn ...>` fields, `Vec<DictBucket>` of
  `Vec<DictElem>`: none expressible in the DSL.

## Findings
* Interface remark (not checked): the RBench `Dict` has fields `keys_dump` and `count` with no C
  counterpart, and `dict_get` returns `Option<&mut [u8]>` where C always returns a value address
  (it inserts the key if absent; `None` only on allocation failure).
* Tool gaps: variadic functions; function-pointer struct fields; arrays of structs with pointer
  fields; flexible array members; Rust enums / `Option<fn>` in the DSL.

## CBMC back end (wave 3)

Run: `SEMADAPT_CBMC_MEM_MB=6000 PYTHONPATH=. python3 eval/crust_status.py --jobs 1 --out /tmp/w3_3 datasets/dict`
(10 s for reference + faults).

**Slice / functions.** No slice: `migration.json` lists the real `c/dict.h`, `c/dict.c` (CBMC compiles
them unchanged) and selects `"functions": ["dict_new"]`, `"backend": "cbmc"`, `N = 2`. One front-end
shim, `wrap/cfront_shim.h`, listed first: the checker's declaration front end (cfront) still parses
every source with its `#include` lines blanked and has no `<stdarg.h>` / `<wchar.h>`, so `va_arg(ap,
void *)` was a syntax error that rejected the whole file. The shim defines `va_start` / `va_arg` /
`va_end` / `wchar_t` only under `#ifndef __CPROVER__`; CBMC (which defines `__CPROVER__`) sees none of
it. cfront then skips the variadic helpers as unsupported and accepts the rest.

**Prescribed interface normalisations.**
* `dict_new(key_type: DictType, key_size: usize, val_size: usize) -> Dict`: kept, with `DictType` the
  RBench fieldless enum (`Char = 0 .. Struct = 10`, the C `dict_type_t` order) via `EnumOf(DictType, key_type)`.
* `Dict` reduced to its scalar part `Dict { key: DictKeyAttr { type_, size }, val: DictValAttr { size },
  mod_, count }`. Dropped: the `Option<fn ..>` callbacks (`copy`, `free`, `hash`, `cmpr`, `malloc`,
  `free`), `alloc`, `buckets: Vec<DictBucket>` (a Vec of Vecs of `DictElem` with `Vec<u8>` keys: no nested
  sequences in the DSL), `key_temp`, `keys_dump`. `count` (Rust-only) is `0` for a fresh dictionary.
* `requires`: `key_type` is one of the 11 enumerators (otherwise the C prints and `exit(1)`s); sizes
  `<= 0xffffffff` (no wrap of the alignment `(size + 7) & ~7`).

**Reference contracts.** `dict_new`: **certified** (A: 3 valid, B: valid; loops fully unwound, scalar
inputs). The contract pins down that the stored key size is `sizeof` of the key type, rounded up to 8
only for `DICT_STRUCT`, and the value size is always rounded up to 8.

**Faults** (`reference/faults.json`, 3/4 rejected):

| fault | verdict |
|---|---|
| key type dropped (every Rust dict is `DictType::Struct`) | REJECTED B |
| key size narrowed to `u16` | REJECTED A (prescribed signature) |
| `DictType` discriminants shifted by one (`Char = 1 .. Struct = 11`) | REJECTED A (`EnumOf` side condition at `key_type = 0`) |
| stored value size truncated to its low byte (`Return.val.size & 0xff`) | accepted: a lossy β is only visible to D, and `dict_new` is not an entry point (a returned `dict_t *` is not an observation the CBMC D-entry harness supports) |

**Findings.**
* No C bug in `dict_new` / `dict_create` within the bound.
* By reading (unchanged from before): `dict_get` inserts on a miss and returns NULL only when the
  reshape's allocation fails; RBench `Option<&mut [u8]>` and the Rust-only `count`/`keys_dump` fields.
* **C bug (confirmed natively, gcc + ASan/UBSan):** `dict_reshape` ends with
  `for (i < new_size) new_list[i].tail->next = NULL;`, which dereferences the NULL `tail` of every
  bucket the rehash left empty. `dict_get` reshapes once a bucket holds more than `mod` = 8 elements, so
  `dict_new(DICT_U64, 0, sizeof(int))` followed by `dict_get(d, 8*k)` for `k = 0..9` (all codes `= 0 mod 8`)
  crashes: `dict.c:80: member access within null pointer`, SEGV in `dict_reshape` called from
  `dict_get` (dict.c:434). Not reachable by the checker (needs a `dict_t *` input or 10 calls; see the
  blockers). Also in the same loop: `curr->prev = new_list[index].tail` is assigned *after* `tail = curr`,
  so a re-linked element's `prev` points to itself.

**Remaining blockers (CBMC back end).**
| construct | functions |
|---|---|
| struct inputs with function-pointer fields: "CBMC harness: struct field x.args.key.copy of type void(*)(void*, const void*)" (tried `dict_create(args: DictArgs)`, reduced to the scalar fields) | `dict_create`, `dict_deserialize`, and every function taking a `dict_t *` |
| variadic functions (`dict_get`, `dict_remove`, `dict_has`): cfront skips them; a non-variadic wrapper would still need a `dict_t *` input | 3 |
| `dict_t *` input state: buckets are an array of structs with pointer fields holding linked lists with a flexible array member; Rust side `Vec<DictBucket>` (nested sequences) | `dict_len`, `dict_key`, `dict_serialize`, `dict_destroy` |
| D-entry observation of a returned pointer (`ret` of type `dict_t *`) | `dict_new` as entry point |

# vec (CRUST-bench, rxi/vec) — nothing in scope

Source: `c/vec.c`, `c/vec.h` (8 functions + macros); prescribed interface `rust_interface/vec.rs`.
No slice, no contracts.

**Why nothing is in scope**: every function has the shape
`f(char **data, int *length, int *capacity, int memsz, ...)` — the buffer pointer is passed
by address (`char **`, pointers to pointers), and the front end rejects every one of them
(`unsupported: parameter type char**`, checked on `vec_swap_`, `vec_splice_`, `vec_expand_`).
In addition:
* `vec_expand_`, `vec_reserve_`, `vec_reserve_po2_`, `vec_compact_`, `vec_insert_` use
  `realloc` (not modelled);
* the element type is erased (`memsz` bytes per element: `vec_swap_` swaps byte by byte,
  `vec_splice_` memmoves `count * memsz` bytes), while RBench is generic
  (`fn vec_swap<T>(data: &mut Vec<T>, ...)`): the DSL has no generic signatures, so even a
  re-staged `T = u8` / `int` slice would not be the prescribed interface;
* the public API is macros (`vec_push`, `vec_pop`, ...), not functions.

## Findings (by inspection)
* `vec_insert_` / `vec_splice_` / `vec_swap_` do not check `idx`, `start`, `count`
  against `*length` (C UB on bad indices); RBench takes `usize` indices on `&mut Vec<T>`, so a
  faithful Rust version must pick a behaviour (panic) for what is UB in C.
* `vec_expand_` / `vec_reserve_` compute `n * memsz` in `int` (overflow for large vectors).
* Tool gaps: pointers to pointers (8/8 functions), `realloc` (5/8), generics.

## CBMC back end (wave 3)

**Slice / functions.** `migration.json`: the real `c/vec.h`, `c/vec.c` plus `c/vec_api.c`, `"backend": "cbmc"`,
`N = 3`. The 8 C functions `vec_*_(char **data, int *length, int *capacity, int memsz, ...)` cannot be harness
inputs directly (`inputs of type char** are not generated yet`, probed on `vec_swap_`), so `c/vec_api.c` instantiates
rxi/vec's **public macro API** at `T = int` (`vec_int_t`, the typedef in `vec.h`): one function per RBench function,
each body exactly the macro (`vec_int_insert` = `vec_insert(v, idx, val)`, `vec_int_splice` = `vec_splice`, …,
`vec_int_expand` / `vec_int_reserve_po2` = `vec_*_(vec_unpack_(v), …)`, which have no macro). So the 8 real
`vec_*_` functions run as callees; 8/8 RBench functions have a contract.

**Prescribed interface normalisations.**
* Generic `Vec<T>` at `T = i32` (the DSL has no generics; the C erases the type to `memsz` bytes).
* `data: &mut Vec<T>` written `v: &mut IntVec` with the one-field newtype `struct IntVec { data: Vec<i32> }`: the DSL
  accepts a `&mut Vec<T>` only as `VecView(p, *len)` with the length behind a *parameter* pointer; here it is the field
  `v->length` (the type checker's "a mutable Vec view needs its length in mutable C memory (*len)").
  α = `IntVec { data: VecView(v.data, v.length, v.capacity) }`, β.post = the same in `Post`; capacity is not part of a
  `Vec`'s value.
* C `int` indices / counts → `usize` (`requires` non-negative); index ranges required (`idx < length`,
  `start + count <= length`): the C has UB outside them, Rust would panic.
* `requires ValidRegion(v.data, v.capacity)`: the `vec_init` state (`data == NULL`, `capacity == 0`) is excluded —
  `VecView(NULL, 0)` is not valid and `&mut Vec` must be a `VecView`.
* `vec_compact` restricted to `length >= 1`: on an empty vector it frees `data` and sets it to NULL; the post-state
  `If(NonNull(v.data), VecView(..), EmptyVec)` is refused on CBMC (`no C representation for the Rust type Vec<_>`).

**Reference contracts** (crust_status: 20 valid, 1 counterexample, 10 timeout, 7 unsupported):

| function | A | B | D | status |
|---|---|---|---|---|
| `vec_int_swap` | valid (bounded) | valid (bounded) | unsupported | inconclusive |
| `vec_int_reserve_po2` | valid (bounded, loop cut by unwind) | valid | unsupported | inconclusive |
| `vec_int_expand` | valid (bounded) | CBMC out of memory (6 GB, `realloc` in two copies) | unsupported | inconclusive |
| `vec_int_compact` (length ≥ 1) | valid (bounded) | valid | unsupported | inconclusive |
| `vec_int_reserve` | **counterexample**: `n * memsz` signed overflow (`n = 1073741825`) | valid | unsupported | **falsified** |
| `vec_int_insert`, `vec_int_splice`, `vec_int_swapsplice` | CBMC out of memory (`memmove`) | out of memory | unsupported | inconclusive |

D is unsupported for all 8 (`observation v of type vec_int_t*`: a struct with a pointer field cannot be compared
across the two runs). The `memmove` harnesses run out of memory at 6 GB in ~25 s, also at `N = 2`, also with a byte-loop
`memmove` instead of `sa_builtins.h`'s `__CPROVER_array_replace` construction and with `--arrays-uf-always` (probed on
copies of the harness); without the call the harness takes 0.3 s.

**Faults** (`reference/faults.json`): 2/4 rejected — `vec_swap` `idx2` mapped from `idx1` (B), `vec_expand` post
from `Pre` (A). Accepted: `vec_swap` post-state dropping the last element (needs D, unsupported here),
`vec_reserve_po2` with `n as u8` (the Rust `Vec` value does not depend on `n`; only the capacity, which a `Vec`'s value
does not carry, and D, which would see it, is unsupported).

**Findings (C bugs, confirmed natively with gcc + ASan/UBSan, `/tmp` programs not kept).**
* `vec_reserve_` (via `vec_reserve`): `n * memsz` overflows `int` for `n > INT_MAX / memsz` — CBMC's counterexample
  `n = 1073741825` on a 2-element `vec_int_t`. Natively: UBSan "signed integer overflow: 1073741825 * 4", then
  `realloc` gets the wrapped size 4, succeeds, and the vector records **capacity 1073741825 for a 4-byte buffer**
  (every later push writes out of bounds). Same pattern (not reachable within `N`): `vec_expand_` (`*capacity << 1`,
  `n * memsz`), `vec_compact_`, `vec_reserve_po2_` (`n2 <<= 1` overflows for `n > 2^30`).
* `vec_insert` macro (by inspection, then natively with a failing `realloc`): the comma operator makes it
  `(err ? -1 : (store, 0)), length++, 0` — it **returns 0 and increments `length` even when the allocation fails**
  (native: `insert r=0 length=1 capacity=0 data=(nil)`); `vec_push` also returns 0 on failure. The RBench
  `vec_insert(...) -> i32` and its test `assert_eq!(vec_insert(..), 0)` inherit the always-0 result. Not checked by
  CBMC: the harnesses run with `malloc` never failing, and `vec_insert`'s harness runs out of memory anyway.
* Interface: `capacity` is not observable through `&mut Vec<T>`; `vec_reserve*` / `vec_compact` change only it.

**Remaining blockers.** `char **` / `T **` inputs (harness), `&mut Vec<T>` whose length is a struct field (DSL type
rule), `VecView(NULL, 0)` / `EmptyVec` in post-states, observations of structs with pointer fields (D), CBMC memory on
`memmove` / `realloc` over symbolic-size blocks, generics.

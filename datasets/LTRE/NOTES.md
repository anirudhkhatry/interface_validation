# LTRE (CRUST-bench) — bitset helpers of a regex-to-DFA compiler

Source: `c/ltre.c` (~43 functions), `c/ltre.h`; prescribed interface: `rust_interface/ltre.rs`.

## Slice (`slice/ltre_slice.c`, verbatim)
`bitset_get` (Rust `bitset_test(bs: &[u8], idx: usize) -> bool`), `bitset_set`
(Rust `bitset_set(bs: &mut [u8], idx: usize)`). 2 of ~43 functions, no edges.

## Excluded
* NFA/DFA graphs: `struct nstate` / `struct dstate` with self-referential pointers
  (`target`, `epsilon0/1`, `next`, `transitions[256]` of pointers) and a flexible array member
  (`uint8_t bitset[]`); the Rust side uses index-based `Vec<NState>` / `Vec<DState>` — a
  representation change the DSL cannot describe (pointer graph → indices).
* Parser (`parse_*`, `ltre_parse`) and `leb128_put/get`: `char **` / `uint8_t **` cursors
  (pointers to pointers); `symset_fmt`, `ltre_decompile`, `ltre_fixed_string`: strings;
  `ltre_compile`, `dfa_serialize`, ...: malloc'd graphs, `realloc`-free but pointer-linked.
* Rust `SymSet` methods (`contains`, `insert`, `invert`, ...) have no C function counterpart
  (the C manipulates `symset_t` arrays inline).

## Prescribed interface (normalisation)
`uint8_t bitset[]` has no length in C; the bitsets passed are `symset_t` (32 bytes) or the
powerset bitsets of the DFA construction. The contract fixes the symbol-set case:
`ValidRegion(bitset, 32)`, `id < 256`, `alpha.bs = Slice(bitset, 32)`, `alpha.idx = id as usize`
(C `unsigned` → `usize`). No ghost variable can be introduced for a variable length (`unknown C
variable: n`), and the DSL has no `/` to write `id / 8 + 1`. N = 32 (a 32-byte region; loop-free,
1 s).

## Reference contracts
10 obligations: 9 valid, **1 counterexample**; `bitset_set` certified, `bitset_get` falsified.
The counterexample is an **interpreter bug**, not a C problem: check D reports that `bitset_get`
returns 2 for one input and 8 for another (`bitset[id/8] & 1 << id % 8`), i.e. the interpreter
does not convert the `int` return expression to `bool` (C `_Bool` conversion gives 1 for both);
the native replay says so: "NOT reproduced natively (ret 1, ret 1): the compiled C disagrees with
the interpreter (interpreter bug)". The contract `beta_ret = Return != 0` is right.

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| `bitset_set`: post-state from `Pre` | rejected by A |
| `bitset_get`: symbol set one byte short (`Slice(bitset, 31)`) | rejected by B (natively confirmed) |
| `bitset_set`: only the first byte passed and written back | rejected by D (natively confirmed) |
| `bitset_get`: index off by one (`idx = id + 1`) | **accepted** (information-preserving) |
(every fault run also shows the spurious D finding on `bitset_get` above)

## Findings
* Prescribed interface adequate for the slice.
* **Tool bug:** a `bool` function returning an `int` expression is not normalised to 0/1 by the
  interpreter (`return x & mask;`), giving spurious D counterexamples (caught by native replay).
* DSL gaps: no ghost variables for array lengths the C does not pass; no `/` in terms.
* Tool gaps: pointers to pointers; pointer-linked graphs vs index-based Rust representations;
  flexible array members.

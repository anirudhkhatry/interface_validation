# bitset (CRUST-bench) — bit set with a flip flag and a heap byte array

Source: `c/bitset.c`, `c/bitset.h` (14 functions); prescribed interface: `rust_interface/bitset.rs`
(`pub struct Bitset { flip: bool, size: usize, count: usize, array: Vec<u8> }` with methods).

## Slice (`slice/bitset_slice.c`, verbatim; preconditions in the contracts)
`cb_bitset_count`, `cb_bitset_size`, `cb_bitset_test`, `cb_bitset_any`, `cb_bitset_none`
(calls `cb_bitset_any` on its own pointer: 1 argument edge), `cb_bitset_all`, `cb_bitset_set`
(`__builtin_popcount`), `cb_bitset_reset` (`memset`), `cb_bitset_flip`. 9 of 14 functions.

## Excluded
* `cb_bitset_new` (Rust `new(nb_bits) -> Self`) and `cb_bitset_delete` (Rust `delete(self)`):
  allocation/free of the struct; not attempted within the budget.
* `cb_bitset_to_string`: returns a NUL-terminated `char *` (Rust `String`).
* `cb_bitset_write`, `cb_bitset_read`: file I/O, `const char *path` (Rust `&str`, `io::Result`).

## Prescribed interface (normalisation)
Methods are written as free functions with the receiver as first parameter:
`&self` → `bs: &Bitset`, `&mut self` → `bs: &mut Bitset` (names `count`, `size`, `test`, ...).
Mapping of the struct (every function):
`Bitset { flip: bs.flip != 0, size: bs.size, count: bs.count, array: VecView(bs.array, L) }`
with `L = __bitset_size(bs.size) = (size + 7) >> 3`. **DSL gap:** terms have only `+` / `-`, so
`L` is written `If(bs.size == 0, 0, If(bs.size <= 8, 1, If(bs.size <= 16, 2, 3)))` under the
precondition `bs.size <= 24` (the bound N = 3 bytes); exact on that domain.
Preconditions: `ValidRegion(bs, 1)`, `bs.flip <= 1` (C `bool`), `ValidRegion(bs.array, L)`,
and for `test` / `set` `idx < bs.size` (the C does not check; Rust would panic on
`array[idx / 8]` beyond the Vec). Mutating functions: `beta_post = Post(Bitset {...})`.

## Idioms
Struct pointer with a heap array field → Rust struct with `Vec<u8>`; C `bool` field → `bool`;
`&self` / `&mut self` receivers; popcount-maintained counter; lazy complement flag.

## Reference contracts (N = 3, 7 s)
47 obligations, all **valid**; 8 certified, `cb_bitset_any` validated.

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| `count`: `flip` dropped from the Rust struct (`flip: false`) | rejected by B |
| `set`: expected post-state from `Pre` | rejected by A |
| `test`: byte array one byte short | rejected by B |
| `set`: `value` polarity inverted | **accepted** (information-preserving) |
| `flip`: expected `flip` not updated (`Pre(bs.flip)` in the post struct) | **accepted**: `Post(flip) = !Pre(flip)` is a function of the Rust input, so no check separates it (intent gap, as NandC's polarity faults) |

The B counterexamples are not replayed natively: `harness: AttributeError: 'CPtr' object has no
attribute 'signed'` (the replay harness does not render struct inputs with pointer fields).

## Findings
* Prescribed interface adequate (fields match C one to one).
* DSL gap: no `/`, `>>` or `*` in terms (the Vec length `(size + 7) >> 3` needs an `If` chain
  over the bounded domain).
* Tool gap: native replay of counterexamples over structs with pointer fields fails.

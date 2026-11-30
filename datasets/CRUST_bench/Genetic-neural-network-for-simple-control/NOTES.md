# Genetic-neural-network-for-simple-control (CRUST-bench) — nothing in scope (floating point)

Source: CBench/Genetic-neural-network-for-simple-control/src (14 C files, ~59 functions; the
`general/` toolbox is copied to `c/`); prescribed interface: RBench/Genetic_neural_network_for_simple_control/src/interfaces/*.rs.
No slice, no contracts.

## Blocking constructs
Every module computes on `float`:

| module | blockers |
|---|---|
| `general/sort.c` `quickSort(float *fit, int *input, int length)` | `float` comparisons on `fit[input[i]]`, `realloc` (the only function whose *output* is integer: the permutation `input`) |
| `general/matrix_math.c` | `struct Matrix { float **matrix; int *sizes; }`: pointer to pointers, `float` |
| `general/general_math.c`, `signal_designer.c`, `pid_controller.c`, `systems_builder.c` | `float`, `rand()`, `FILE *`, `float (**func_ptr)(float*)` |
| `genetic/*.c` | `struct Pop { float **pop; float **S; ... }`, `rand()`, `float` fitness |
| `neural/*.c` | `struct NN` with nested `Matrix *` arrays, activation functions on `float` |

The handful of functions without a `float` in their signature (`createMatrix`, `matrixDelete`,
`clearPopulation`, `selrand`, `crosov`, `createNewPidController`, ...) allocate, free or copy
`float **` rows, or call `rand()`.

## Findings (by reading)
* `quickSort`: `realloc(arrayMore, indexMore * sizeof(int))` with `indexMore == 0` may return
  NULL (or a unique pointer) and is later `free`d — fine — but a NULL result for a non-zero size
  is never checked. Elements equal to the pivot all go to `arrayMore`, so the recursion depth is
  O(n) on constant arrays (correct, slow).
* Tool gaps: floating point, pointers to pointers, `realloc`, `rand`, I/O.

## CBMC back end (wave 3)

Run: `SEMADAPT_CBMC_MEM_MB=6000 PYTHONPATH=. python3 eval/crust_status.py --jobs 1 --out /tmp/w3_3 datasets/Genetic-neural-network-for-simple-control` (62 s).

**The main blocker remains, on the CBMC back end too: floating point in signatures.** The CBMC back
end still takes every function's declaration from the checker's own front end (cfront, `load_project`),
which has no `float` / `double` types: every function with a float parameter, result or struct field
is skipped ("type float"), so no contract for it can even be proposed. (The W1-decls extractor with
`CFloat` exists, `semadapt/cbmc/decls.py`, but is not used for the function list.) That is all 59
functions of this project except `quickSort`'s workaround below.

**Slice / functions.** `quickSort(float *fit, int *input, int length)` only *reads* `fit` (it sorts the
index array `input` by `fit[input[i]]`). `wrap/sort_bits.c` includes the real `c/general/sort.c`
verbatim (the `#include` is invisible to cfront) and defines `quickSort_bits(uint32_t *fit, int *input,
int length)`, which calls the real `quickSort((float *) fit, ...)`: the floats are passed as their
IEEE-754 bit patterns and CBMC reads them back bit-exactly as `float`. `include/general/sort.h` is a copy
of the original `include/toolbox/general/sort.h` (sort.c includes `"general/sort.h"`). `N = 2`.

**Prescribed interface normalisations.** RBench `fn quickSort(fit: &mut Vec<f32>, input: &mut Vec<i32>, length: i32)` →
`fn quickSort(fit: &mut [u32], input: &mut [i32], length: i32)`: `f32` values as their bit patterns
(`f32::to_bits`, a bijection, so B/D lose nothing; the C only compares them); `&mut Vec<_>` as
`&mut [_]` (the length never changes; a mutable `Vec` view needs a C length cell). `fit` has `length`
entries (the population); `requires`: every `input[i]` is in `[0, length)` (Count sum, exact for
`length <= 2 = N`); `length >= 0` (an empty Rust `Vec` is allowed).

**Reference contract.** `quickSort_bits`: **inconclusive** (A: type check valid; non-vacuity, A
semantics and B: CBMC resource limit). The harness fails with "too many addressed objects: maximum
number of objects is set to 2^n=256 (with n=8)": the recursion is unrolled `N + 3` levels deep with two
`malloc`s and two `realloc`s per call; the tool has no `--object-bits` option, and the runner reports
the exit code 6 as "ran out of memory" when `SEMADAPT_CBMC_MEM_MB` is set. Run by hand with
`--object-bits 12`, the assertion run needs more than 6 GB ("Out of memory"). `N = 1` does not help
(same failure at unwind 4).

**Faults** (`reference/faults.json`, 2/3 rejected): `length` narrowed to `i16` — REJECTED A (prescribed
signature); sorted indexes from the pre-state (`Pre(SliceMut(input, length))`) — REJECTED A;
fitness slice one element short — undecided (same resource limit).

**Findings.**
* **C bug (confirmed natively, gcc + ASan):** `quickSort(fit, input, 0)` reads `input[0]`
  (`int midle = input[index]`, sort.c:51, with `index = 0 / 2`) outside an empty array:
  heap-buffer-overflow READ of size 4. The Rust signature admits an empty `Vec`. Would be check A's
  undefined-behaviour finding if the harness fit in CBMC's object limit.
* By reading (as before): `realloc(p, 0)` results are never checked; elements comparing unordered with
  the pivot (`NaN` fitness) go to neither side and are lost — `input` then keeps stale entries (not a
  permutation any more); RBench `fit: &mut Vec<f32>` although `fit` is only read.

**Remaining blockers.**
| construct | functions |
|---|---|
| `float`/`double` in signatures or struct fields (cfront, used for declarations by the CBMC back end) | all 59 functions (only `quickSort` worked around) |
| CBMC object limit (`--object-bits` not configurable) + recursion with allocation | `quickSort` |
| `float **` matrices, `rand()`, `FILE *` I/O, function-pointer arrays | `matrix_math`, `general_math`, `signal_designer`, `pid_controller`, `systems_builder`, `genetic/*`, `neural/*` |

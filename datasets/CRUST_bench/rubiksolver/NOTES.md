# rubiksolver (CRUST-bench) — Rubik's cube model, heap, hash table, solver

Source: `c/rubik_model.c`, `c/rubik_model.h`, `c/helpers.h` (heap/hash/solver in CBench);
prescribed interface: `rust_interface/rubik_model.rs`.

**Slice** (`slice/rubik_slice.c`, verbatim + `//@ requires` + `#include <assert.h>` for the native
replay): `adjacent_left`, `adjacent_right`, `adjacent_cw` (calls left/right), `adjacent_ccw`
(calls left/right), with the `color` enum and the `REAR`/`CYCLE_L`/`CYCLE_R`/`IS_ODD` macros.
4 of 31 C functions (without `main`).

**Excluded**
- Everything on `cube_t = color **` (pointer to pointer, 6 malloc'd rows; Rust `[[Color; 8]; 6]`):
  `populate_initial`, `populate_specific` (2-D array parameter), `cube_free`, `cube_hash`,
  `ecube_init`, `cube_clone`, `new_cube_rotate_face`, `rotate_face`, `print_cube` (printf),
  `cube_compare_equal`, `find_entropy`. (Nested arrays are not expressible in the DSL either.)
- `test_adj_functions`: printf of string literals (a test).
- `heap/heap.c`, `hash/hash.c`: `void*` elements, `void**` arrays, function-pointer fields,
  `realloc`-like growth with a float factor (`GROW_FACTOR 1.5f`); Rust generic `Heap<T>` /
  `Hash<T>` with boxed closures. `solve_rubik.c`: `void*` comparators, `main`.
- `helpers.h`'s `typedef enum {false, true} bool;` is not copied (it clashes with the front end's
  `bool`/`true`/`false`; unused by the slice).

**Prescribed interface** (normalised): the RBench `Color` is a `#[repr(u8)]` field-less enum whose
discriminants equal the C enum values (`Red = 0` … `White = 5`). The DSL has no enum types, so
`Color` is written as its `u8` discriminant: `fn adjacent_cw(rotating_face: u8, around: u8) -> u8`
(alpha `x as u8`, beta `Return as u8`, `requires 0 <= x <= 5`). The C functions are `static`;
RBench makes them `pub`.

**Idioms**: C enum ↔ Rust enum (discriminant mapping); modular arithmetic macros; `assert` as a
precondition (`around != REAR(rotating_face)`, written without `%` as two implications).

## Reference contracts (N = 2)
24 obligations, all valid (5 s); all 4 functions **certified**. No data-flow edges (the callers
pass their scalar parameters straight through; argument edges exist only for pointers).

## Faults
| fault | result |
|---|---|
| `adjacent_cw`: the C `assert` not carried into the precondition | **accepted** (tool gap: `assert` is a no-op in the front end, as in libbase122) |
| `adjacent_left`: operands swapped | **accepted** (intent gap: bijective re-labelling) |
| `adjacent_right`: second operand dropped | rejected by B (natively confirmed: 2 vs 5) |
| `adjacent_ccw`: result reported as the input face | rejected by D (natively confirmed) |

## Findings
- Prescribed interface adequate for the slice, modulo the enum normalisation (no enum types in
  the DSL — the main gap for this project together with `color **`).
- **C test bug** (`test_adj_functions`): `assert_verbose(adjacent_ccw(RED, GREEN == BLUE));` has a
  misplaced parenthesis: it evaluates `adjacent_ccw(RED, RED)` (= GREEN = 1) and asserts that it is
  non-zero, so it always passes and tests nothing (the intended check was `== BLUE`).
- Tool gaps: `assert` ignored (a failing C assert should be an error/precondition violation);
  native replay needs the slice to `#include <assert.h>` itself (without it, the replay fails to
  link: "ld returned 1 exit status"; the front end strips includes, so adding it is harmless).

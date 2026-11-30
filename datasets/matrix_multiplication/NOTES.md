# matrix_multiplication (CRUST-bench) — float matrix products (nothing in scope)

Source: CBench/matrix_multiplication/{matrix.c, utils.c, include/*.h} (8 functions; main.c, tests/ not
counted); prescribed interface: RBench/matrix_multiplication/src/interfaces/{matrix,utils}.rs.

## Slice
None. `c/` and `rust_interface/` hold the sources; there is no `migration.json`.

## Excluded (all functions)
| function | blocking constructs |
|---|---|
| `generate_matrix(float ***, int, int, bool)` | pointer to pointer to pointer, `float`, `rand()` |
| `free_matrix(float ***, int)` | pointers to pointers |
| `multiply`, `algorithm1`, `algorithm3` | `float **` (pointer to pointer), `float` arithmetic |
| `algorithm2` | as above + AVX intrinsics (`__m256`, `_mm256_loadu_ps`, ...): `parse_c` fails (`C parse error ... before: m_a`) |
| `print_array`, `print_float_array` | `printf` of floats, `strcmp` on strings |

Rust maps the matrices to `&[Vec<f32>]` / `&mut [Vec<f32>]` / `Vec<Vec<f32>>`.

## Findings
* **C bug (by inspection)**: `generate_matrix` with `random == false` allocates each row with
  `malloc(sizeof(ARRAY_TYPE) * x)` but fills `y` columns: a heap buffer overflow whenever `y > x`
  (the `random` branch correctly uses `y`).
* `multiply` returns -1 on a dimension mismatch; the Rust `multiply(..) -> i32` keeps the status, but the
  dimensions (`x1, y1, x2, y2`) are implicit in the slice/Vec lengths — fine.
* Tool gaps: floating point (8/8 functions), pointers to pointers (6/8), SIMD intrinsics, strings.

## CBMC back end (wave 3)

### Slice / functions
No slice. `migration.json` lists the real sources (`c/cfront_shim.h`, `c/matrix.h`, `c/matrix.c`),
`"backend": "cbmc"`, `N = 2`, and selects `algorithm1`, `algorithm3`, `multiply`, `generate_matrix`,
`free_matrix`. `c/cfront_shim.h` is for the cfront declaration pass only (empty for gcc / goto-cc /
CBMC, which define `__GNUC__`): cfront strips `#include` lines, so without it `__m256` in `algorithm2`
is an unknown type name and pycparser rejects the whole file. With it the file parses, but **cfront
drops every function of the project** (`CProgram.unsupported`: `generate_matrix`, `free_matrix`,
`multiply`, `algorithm1`, `algorithm2`, `algorithm3`: "type float"; `utils.c`'s `print_array`,
`print_float_array` likewise), so the CBMC back end has no function to check: 0 of 8 functions.
`goto-cc` itself parses both files (`eval/cbmc_diff_parse.md`: 8/8 harnesses compile), i.e. the
blocker is the project model, not CBMC. No `reference/` was written.

### Prescribed interface normalisations / reference contracts / faults
None (nothing checkable). What a contract would additionally need, once float functions reach the
CBMC back end:
* `float **m` (rows of `y` floats) -> `&[Vec<f32>]`: a sequence of sequences. The DSL has no term that
  maps a C array of row pointers to `Vec<Vec<f32>>` (no nested `Slice` / comprehension), and the
  harness does not generate pointer-to-pointer inputs (`make_inputs`: only scalars, structs and
  pointers to integers / structs) nor `float` scalars or blocks.
* `generate_matrix(float ***matrix, ...)` -> `Vec<Vec<f32>>` result: a triple pointer out-parameter.
* `algorithm2`: AVX intrinsics (`_mm256_loadu_ps`, `_mm256_mul_ps`) have no CBMC body (inconclusive).

### Findings (unchanged, by inspection)
* **C bug**: `generate_matrix(.., random = false)` allocates rows of `x` floats but writes `y` columns
  (heap overflow when `y > x`).
* `algorithm2` assumes `size` is a multiple of 8 (unrolled `j` / `k` loops of 8) and reads past the rows
  otherwise; `multiply(.., method = 2)` passes `x1` without checking it (by reading).

### Remaining blockers
* cfront rejects `float` types, so float functions never reach the CBMC back end (all 8 functions).
* Pointers to pointers (`float **`, `float ***`) as harness inputs and as contract terms
  (`Vec<Vec<f32>>`); `float` inputs in harnesses.
* SIMD intrinsics without CBMC models.

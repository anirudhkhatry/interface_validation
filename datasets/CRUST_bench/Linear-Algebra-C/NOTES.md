# Linear-Algebra-C (CRUST-bench) — almost entirely floating point

Source: `c/matrix.c`, `c/vector.c`, `c/utils.c`, `c/linear-algebra.h`, `c/utils.h`;
prescribed interface `rust_interface/{utils,matrix,vector,linear_algebra}.rs`.

**Slice** (`slice/la_slice.c`, verbatim): `exclusiveOr` (1 of ~87 C functions).

**Excluded**
* All matrix / vector functions (~83): `matrix { int rows, cols; double *data; }`,
  `vector { int cols; double *data; }` — the front end rejects every function on them at
  parse time (`type double`), even the integer-only ones (`matrixSize`, `vectorSize`,
  `isSquareMatrix`, `hasSameDimensions`), and the RBench structs hold `Vec<f64>`.
  Many also take `matrix **` / `vector **` (`fillMatrix`, `fillVector`).
* `roundn` (double, `pow`, `round`), the project's own `assert(int)` (RBench
  `custom_assert`: `printf`, `printCallStack`, `exit`), `printCallStack` (`backtrace`,
  `char **`).

**Prescribed interface**: `fn exclusive_or(a: bool, b: bool) -> bool`, unchanged.

## Reference contracts (N = 2)
5 obligations, all valid; `exclusiveOr` **certified** (`requires a <= 1 && b <= 1`, C `_Bool`).

## Faults
| fault | verdict |
|---|---|
| second operand dropped (`alpha.b = a != 0`) | rejected by B (natively confirmed) |
| result polarity inverted | **accepted** (intent gap) |
| C bool returned unchanged | rejected by A (type) |

## Findings
* No interface problem for the slice. The project is out of scope for the method as it stands:
  floating point (and `T **` out-parameters) block 86 of 87 functions.

# Math-Library-in-C (CRUST-bench) — integer slice of a floating-point maths library

Source: CBench/Math-Library-in-C (`include/castom_math.h`, `source/castom_math.c`, copied to `c/`);
prescribed interface: RBench/Math_Library_in_C/src/interfaces/castom_math.rs (`rust_interface/`).

## Slice (`slice/math_slice.c`, verbatim, no annotations)
`castom_abs` — 1 of 16 defined C functions (17 declared). No edges.

## Excluded
* `castom_acos, asin, atan, ceil, cos, exp, fabs, floor, fmod, log, pow, sin, sqrt, tan, trunc` (15):
  `double` parameters / `long double` results, `0.0/0.0` NaN constants — floating point is outside the C subset
  (and the RBench `f64` results are outside the DSL).
* `castom_factorial`: declared in `castom_math.h` and in RBench (`fn castom_factorial(n: u64) -> u64`) but
  **has no definition** in the C sources — nothing to map.

## Prescribed interface
`fn castom_abs(x: i32) -> i32`, used verbatim.

## Idioms
Scalar identity mapping (`int` -> `i32`).

## Reference contracts (N = 2)
`alpha.x = x`, `beta = Return`, no precondition (the C declares none, and the Rust domain is all of `i32`).
3 obligations: 2 valid, **1 counterexample** (A: "D excludes undefined behaviour"), status **falsified**.
The counterexample is real and natively confirmed with UBSan: `castom_abs(-2147483648)` evaluates `-x` on
`INT_MIN` ("negation of -2147483648 cannot be represented in type 'int'").
With `requires x != -2147483648` the contract is clean: 5 obligations valid, **certified** (the faults below
carry that precondition so that only the injected error is measured).

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| result truncated to its low byte (`Return as u8 as i32`) | rejected by D (merges results the caller observes) |
| input narrowed to its low byte (`alpha.x = x as i8 as i32`) | rejected by B (natively confirmed: 515 vs 3) |
| declared `fn(u32) -> u32` | rejected by A (prescribed signature) |

## Findings
* **C bug**: `castom_abs(INT_MIN)` is signed-overflow UB; the prescribed `i32 -> i32` admits that input, so a
  Rust implementation must pick a behaviour (`wrapping_abs` / panic) the C does not define.
* **Interface problem**: RBench declares `castom_factorial`, which the C never defines.
* Tool gap (minor): a constant alpha term (`alpha.x = 0`) fails evaluation in B ("cannot compare LitV with
  LitV"), so a "dropped argument" fault had to be phrased differently.

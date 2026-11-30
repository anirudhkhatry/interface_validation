# bigint (CRUST-bench) — decimal big integers (header-only library)

Source: `CBench/bigint/src/bigint.h` (`c/`, 35 functions); prescribed interface:
`RBench/bigint/src/interfaces/bigint.rs` (`rust_interface/`).

**Slice** (`slice/bigint_slice.h`, verbatim + `//@ requires`): 19 of 35 functions — `bigint_zero`,
`bigint_is_64_bit`, `bigint_remove_leading_zeros`, `bigint_from_int`, `bigint_to_int`, `bigint_copy`, `bigint_gt`,
`bigint_eq`, `bigint_eqzero`, `bigint_ltzero`, `bigint_gtzero`, `bigint_lezero`, `bigint_gezero`, `bigint_abs`,
`bigint_ge` (calls `gt`, `eq`), `bigint_lt` (calls `ge`), `bigint_le` (calls `gt`), `bigint_is_even`,
`bigint_is_odd`. Every comparison calls `bigint_remove_leading_zeros(&copy)` on its by-value arguments.

**Excluded**: `bigint_from_string` (`strlen`, string input), `bigint_print` (`printf` of digits), `bigint_add` /
`bigint_mul` (`realloc` when a carry remains), `bigint_sub` (calls `add`), `inc` / `dec` / `divmod` / `div` / `mod` /
`pow` / `fast_pow` / `modinv` / `sqrt` / `is_prime` (all reach `add`/`sub`/`from_string("1")`: realloc and string
literals), `bigint_delete` (only `free`).

**Prescribed interface** (normalised):
* methods written as free functions, receiver first: `is_64_bit(&self)` → `fn is_64_bit(n: &BigInt) -> bool`,
  `remove_leading_zeros(&mut self)` → `fn remove_leading_zeros(n: &mut BigInt)`, likewise `to_int`, `copy`, `is_zero`
  (= `bigint_eqzero`), `lt_zero`, `gt_zero`, `lezero`, `gezero`, `abs`, `is_even`, `is_odd`; `zero()`,
  `from_int(n: i64)`; free functions `gt/lt/ge/le(a: &BigInt, b: &BigInt) -> bool`; `PartialEq::eq` →
  `fn eq(a: &BigInt, b: &BigInt) -> bool`.
* **`BigInt { negative: bool, digits: Vec<u8> }` is written with `digits: Vec<i64>`**: the C stores digits as
  `int64_t`, and the DSL cannot express an element-wise narrowing cast of a sequence (`VecView(..) as Vec<u8>` is
  rejected: "Cast applies to integers (or same-width integer slices) only"). Under the digit invariant (0..9) the
  `i64 → u8` map is a bijection, so the change does not affect B/D.

**Idioms**: struct by value with a heap pointer field (`bigint` = `{bool, int64_t *digits, size_t size}`) →
`&BigInt` with `digits = VecView(digits, size)`; object invariant in `requires`: `is_negative <= 1`, `size >= 1`,
`ValidRegion(digits, size)` and "all digits in 0..9", written as
`Count(s, 0) + ... + Count(s, 9) == size` (the DSL has no quantifiers); `&BigInt` parameters get
`Frame(Slice(x.digits, x.size))` (an immutable borrow must leave the digits unchanged).

## Reference contracts (N = 2; N = 3 took 10 min and timed out on `ge`/`lt`)
71 obligations: 61 valid, **10 counterexamples** (315 s). Statuses: `bigint_zero`, `is_64_bit`, `abs`,
`is_even`, `is_odd` **certified**; `remove_leading_zeros`, `from_int`, `to_int`, `copy` **validated**;
**10 functions falsified by A — a real C bug**: `gt`, `eq`, `eqzero`, `ltzero`, `gtzero`, `lezero`, `gezero`, `ge`,
`lt`, `le` violate `Frame(Slice(n.digits, n.size))`.

**C bug (aliasing through a by-value struct)**: the comparisons take `bigint` *by value* and call
`bigint_remove_leading_zeros(&a)` on their copy. The copy shares the `digits` buffer with the caller, and
`remove_leading_zeros` `memmove`s the digits left and shrinks only the *copy's* `size`. The caller's bigint keeps
its old `size` over shifted digits, i.e. **its value changes**. Witness from A: `n = {digits [0, 5], size 2}`;
natively confirmed (gcc, the original header): before `bigint_gtzero(a)` `to_int(a) = 5`, after it `55`.
Any bigint with leading zeros (e.g. from `bigint_from_string("007")`) is corrupted by a mere comparison; the
`divmod` loop (`while (bigint_gtzero(numerator))`) is affected. The Rust signatures (`&BigInt`) forbid this
mutation, so a faithful Rust port necessarily differs from the C on such inputs. The checker's own native replay
failed here (harness `TypeError` on struct-with-pointer witnesses — tool bug); the confirmation above is manual.

**Tool gaps hit**: D cannot compare pointer-valued results (`bigint_zero`, `from_int`, `copy`, `abs` return a
`bigint` whose `digits` is a heap pointer: "cannot compare PtrV with PtrV"), so they are *not* entry points (A, B
only); the D cut of `remove_leading_zeros` inside `from_int` fails with `'@&result#2->digits'` (address-of-local
struct, tool bug); no element-wise narrowing casts; no `∀` over array elements (worked around with `Count`).

## Faults (each run ~5 min; each repeats the reference's 10 A counterexamples)
| fault | verdict |
|---|---|
| `to_int`: sign dropped (alpha `negative` always false; written `n.is_negative == 2` because the DSL has no `false` literal — a bare `false` fails A as an unknown name) | rejected by B |
| `remove_leading_zeros`: expected post-state from `Pre` | rejected by A (post-state correspondence) |
| `is_even`: polarity inverted | **accepted** (information-preserving: intent gap) |
| `from_int`: last digit dropped from the result | **accepted** — tool gap: `from_int` returns a struct with a heap pointer, so it cannot be a D entry point ("cannot compare PtrV with PtrV"), and B only checks that the (lossy) result is a function of the input |

## Findings
* **C bug**: comparisons mutate their by-value arguments' shared digit buffer (above).
* **Interface**: `remove_leading_zeros(&mut self)` matches the C; `inc`/`dec` return `()` in Rust while the C returns
  the new value (redundant: also stored in `*n`); `divmod(&self, other) -> (Self, Self)` replaces the out-parameter —
  adequate. The Rust `digits: Vec<u8>` narrows the C `int64_t` digits: only adequate under the 0..9 invariant, which
  `bigint_mul`'s intermediate (unnormalised) digits violate inside the function but not at its boundary.

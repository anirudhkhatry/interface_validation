# c-aces (CRUST-bench) — Common.c / Common.h slice

**Slice** (`slice/common_slice.{h,c}`, verbatim + `//@ requires`): `gcd`, `xgcd`, `are_coprime`,
`max`, `min`, `clamp` (+ `Xgcd`, `Pair` structs). Call graph: `are_coprime → gcd`,
`clamp → min, max`; data-flow edge `min → max.b @ clamp`.

**Excluded**: `normal_rand` (double, sqrt/log/cos), `randrange`, `randinverse` (rand()), all of
Aces/Channel/Matrix/Polynomial (malloc'd arrays inside structs, run-time pointers in structs).

**Prescribed interface** (`rust_interface/common.rs`): free functions over `u64`, `Xgcd`/`Pair`
structs, `are_coprime -> bool`. Used verbatim (`mut` parameter markers dropped).

**Idioms**: u64 scalars, struct-by-value return → Rust struct, int truth value → `bool`,
parameter renaming (`xgcd(x, y)` → `xgcd(a: u64, b: u64)`), loops (Euclid), nested call edge.

**Preconditions added**: `gcd`/`are_coprime`: `x > 0 && y > 0` (C loops forever on 0);
`xgcd`: `x, y < 2^62` (C casts `x / y` to `int64_t`).

## Reference contracts (N = 2, budget 30 s/obligation)
29 obligations: 26 valid, 3 timeout. Statuses: `max`, `min`, `clamp` **certified**; `gcd`,
`are_coprime` validated (loops); `xgcd` **inconclusive** (A2, B, D time out: 64-bit symbolic
`/` and `%` inside the unrolled Euclid loop; still undecided with a 240 s budget).

## Faults (`reference/faults.json`)
| fault | result |
|---|---|
| xgcd drops coefficient b | **not decided** (xgcd D times out) |
| xgcd swaps a and b | accepted (information-preserving; the intent gap) |
| are_coprime returns the C int | rejected by A (type: `int` vs `bool`) |
| clamp swaps min/max in alpha | accepted (bijective re-encoding; intent gap) |
| are_coprime polarity flipped | accepted (information-preserving; intent gap) |

## Findings
- Prescribed interface is adequate for the slice.
- Information-preserving reinterpretations (swapped fields, swapped arguments, negated bool)
  are not detectable by adequacy checks — 3 of 5 faults.
- 64-bit division in loops makes two-copy queries intractable for z3 here.

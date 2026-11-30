# fft (CRUST-bench) — integer helpers of a radix-2 FFT

Source: `c/fft.c`, `c/fft.h`; prescribed interface: `rust_interface/fft.rs`.

**Slice** (`slice/fft_slice.h`, verbatim + `//@ requires`): `fft_clz` (the portable `#else`
definition: the front end undefines `__GNUC__`, so this is the definition the checker sees; the
GNU branch is a `_Generic` over `__builtin_clz*`) and `next_reversed_n` (calls `fft_clz`).
2 of 7 C functions (+ the 8 `FFT_COMPLEX_*` macros that RBench turns into `FftComplex` methods).

**Excluded**: `rader`, `rader_inplace`, `fft_raw`, `fft`, `fft_inplace`, and all `FftComplex`
methods (`add`, `sub`, `mul`, `self_mul`, `copy`, `swap`, `set_one`, `unit_root_recip`):
`struct fft_complex` has `float` fields, `cos`/`sin` — floating point is outside the subset.

**Prescribed interface**: `fn fft_clz(n: usize) -> usize`, `fn next_reversed_n(reversed_n: usize,
shift: usize) -> usize` — used unchanged.

**Idioms**: `size_t` → `usize`; bit tricks (count leading zeros by halving, bit-reversed
increment); a precondition that is a bit-pattern property.

## Reference contracts (N = 8)
11 obligations, all valid (~60 s); both functions **certified**.
- `fft_clz`: `requires n != 0`.
- `next_reversed_n`: `requires shift >= 1 && shift <= 63` and, for each k in 1..63,
  `shift == k => reversed_n < 2^(64-k) - 1` (the DSL has no `<<`, so the bit-pattern domain is
  written as 63 implications): `reversed_n` is a bit-reversed index of a 2^(64-shift)-point FFT
  other than the all-ones one.

## Faults
| fault | result |
|---|---|
| `fft_clz`: argument through a 32-bit intermediate (`(n as u32) as usize`) | rejected by B (natively confirmed: 63 vs 31) |
| `fft_clz`: precondition `n != 0` dropped | **accepted** (see tool gap 1) |
| `next_reversed_n`: result reported as the input (`beta = reversed_n`) | rejected by D (natively confirmed) |
| `next_reversed_n`: arguments swapped | accepted (intent gap: bijective re-labelling) |
| `next_reversed_n`: `shift: u32` instead of `usize` | rejected by A (prescribed signature) |

## Findings
- **C bug (UB), outside the slice but caused by a sliced function**: `rader` calls
  `next_reversed_n(reversed_n, shift)` once more after its last element, with
  `reversed_n = size - 1` (all ones). Then `count_leading_ones = 64 - shift` and
  `reversed_n >>= shift + count_leading_ones` shifts by 64: UB. Natively confirmed with UBSan
  (`next_reversed_n(7, 61)`: "shift exponent 64 is too large"). The result is discarded, so the
  program works on x86, but a Rust port of the same code panics (`attempt to shift right with
  overflow`) in debug builds. `fft` with `logsize == 0` (allowed: `fft_raw` handles it) also
  shifts by 64 in `rader`. The reference precondition excludes exactly these inputs.
- **Tool gap 1 (non-termination)**: `fft_clz(0)` never terminates in the portable definition
  (`half` reaches 0 and `!(0 >> 0)` stays true); the GNU definition is UB (`__builtin_clzl(0)`).
  With the precondition dropped, the checker still reports `fft_clz` **certified**: paths that
  exceed the loop bound are dropped and termination is an assumption, so a hang on a reachable
  input is not reported.
- **Tool gap 2 (shift UB)**: shift amounts >= the width are not treated as UB. Without the
  second precondition of `next_reversed_n`, it is still **certified**, although the inputs it
  then admits shift by 64 (above).
- **Tool gap 3 (expressiveness)**: no `<<`, `&`, `%` or `*` in DSL predicates, so the natural
  precondition "`reversed_n` is not all ones in its low 64-shift bits" needed a 63-way case split.
- Prescribed interface adequate for the slice.

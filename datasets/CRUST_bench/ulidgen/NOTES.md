# ulidgen (CRUST-bench) — nothing in scope

Source: CBench/ulidgen/src (`ulid.c`, `ulidgen.c`, `ulid.h`, copied to `c/`); prescribed interface:
RBench/ulidgen/src/interfaces/{ulid.rs, ulidgen.rs} (`rust_interface/`).

## Slice
None (0 of 2 C functions). No `migration.json` / `reference/`.

## Excluded (blocking constructs)
* `ulidgen_r(char ulid[27])` (-> `fn ulidgen_r(ulid: &mut [char; 27])`):
  - `static const char *b32alphabet = "0123..."` — string literal (and a pointer-typed static);
  - `clock_gettime` (time) and `getentropy` (randomness): non-deterministic inputs, no model;
  - `strchr` (string library), `nanosleep`, `abort`;
  - recursion (`ulidgen_r(ulid)` after the sleep);
  - compound literal `&(struct timespec){0, 1234567}`.
  The deterministic core ("increment the random part in place") is not a separate function, so there is nothing
  to slice without rewriting the C.
* `main(argc, argv)` (-> `fn main(argc: i32, argv: &[&str]) -> i32`): `getopt`, `atol`, `getdelim`, `printf`,
  `puts`, `exit` — strings, I/O, pointers to pointers.

## Prescribed interface
`ulidgen_r(ulid: &mut [char; ULID_LENGTH])` maps a C `char` buffer onto Rust `char` (a 4-byte Unicode scalar):
even with strings in scope the DSL has no `char` type and no element-wise conversion `i8 -> char`.
`main(argc, argv: &[&str])` — `&str` out of scope.

## Findings
* Interface remark: `[char; 27]` keeps C's NUL slot (`ulid[26] = 0`) inside a Rust `char` array; a faithful
  Rust API would rather return `String` / `[u8; 26]`.
* Tool gaps: string literals / static string tables, time and entropy sources, recursion, `char` element type.

## CBMC back end (wave 3)

### Slice / functions
No slice: `migration.json` lists `c/env_model.h` and the real `c/ulid.c`; `"backend": "cbmc"`,
`"functions": ["ulidgen_r"]`, `N = 27` (the buffer is `char[27]`: `ValidRegion(ulid, 27)` needs blocks
of 27 elements), `"cbmc": {"unwind": 36}` (CBMC's `strchr` model walks the 33-byte alphabet: with the
default unwind `N + 3 = 30` the paths where `buf[i]` is `'Y'`, `'Z'` or NUL were cut and the bug below
was missed). 1 of 2 C functions (`main` in `ulidgen.c`: `getopt`, `getdelim`, `printf`, `argv`).

`c/env_model.h` (not part of the project) models the environment, which CBMC has no bodies for (a
reachable body-less call makes every check inconclusive):
* `clock_gettime`: an arbitrary realistic time, `0 <= tv_sec < 2^40`, `0 <= tv_nsec < 10^9` (so
  `tv_sec * 1000` cannot overflow — the real clock is far below);
* `getentropy`: arbitrary bytes (`__CPROVER_havoc_object`), success;
* `nanosleep`: `__CPROVER_assume(0)` — it is reached only when the 80-bit random part overflowed within
  one millisecond (all 16 random characters `'Z'`), after which `ulidgen_r` sleeps and calls itself.
  Unrolling that recursion to the unwind depth ran out of memory (6 GB, 26 s), so **these executions are
  excluded** (probability 2^-80 per call); everything else is covered.

### Prescribed interface normalisations
`fn ulidgen_r(ulid: &mut [char; ULID_LENGTH])` is written `fn ulidgen_r(ulid: &mut [i8])` with
`SliceMut(ulid, 27)`: the DSL has no element-wise byte -> `char` conversion (only scalar `b as char`),
and `alpha` of a `&mut [T]` must be a bare `SliceMut` (a cast `as &mut [u8]` is rejected), so the C
`char` element type is kept. On the ASCII alphabet the two are in bijection.

### Reference contract (`reference/contracts.json`)
`ulidgen_r`: `requires ValidRegion(ulid, 27)`, `alpha SliceMut(ulid, 27)`, `beta_post
Post(SliceMut(ulid, 27))`, obligations `ulid[26] == 0` after the call, `FrameOutside(ulid, 27)`.
**falsified** (A: 3 valid, 1 counterexample): undefined behaviour, `ulid.c:48` reads `s[1]` outside the
alphabet literal, on `ulid = "87AE4XNDHZZZZZZZZZZZZZZZZ\0\0"` (time prefix equal to the modelled clock,
random part `Z...Z` then NUL). Kept: a real C bug (below), confirmed natively. B is not run on a contract
that fails A; with the earlier unwind 30 (bug path cut, A passing) B was **refuted**: two runs on the
same buffer give different ULIDs (the random part comes from `getentropy`). That counterexample is
expected — the prescribed `&mut [char; 27] -> ()` hides the clock and the entropy source, so no
deterministic Rust function realises it; it is not a mapping mistake.

### Faults (`reference/faults.json`): 2 / 3 rejected
| fault | verdict |
|---|---|
| buffer mapped as 26 characters (the C writes the NUL at `ulid[26]`) | **not rejected**: its only failing finding is A's undefined behaviour, which the reference already fails with (masked) |
| post-state taken from `Pre` | rejected by A (beta does not read the post-state) |
| buffer of 26 bytes required | rejected by A (the C writes `ulid[26]` outside the block) |

### Findings
* **C bug, confirmed natively** (gcc + ASan, clock interposed to a fixed time, buffer with the matching
  time prefix and `ulid[25] = 0`: `global-buffer-overflow ... READ of size 1 ... ulid.c:48`, 0 bytes past
  the 33-byte alphabet): in the same-millisecond path `strchr(b32alphabet, buf[i])` with `buf[i] == 0`
  returns the alphabet's terminator, and `buf[i] = *(s+1)` reads one byte past the string literal. The
  "invalid character" fallback (`if (s) ... else randomize`) misses NUL. Reachable through the
  prescribed interface: a Rust `[char; 27]` may hold `'\0'` in the random part.
* Interface: the prescribed signature hides the clock and the entropy source (B refutation above); the
  buffer doubles as hidden state (monotonicity within a millisecond) — a Rust API returning a fresh
  `String` / `[u8; 26]` would expose neither. `[char; 27]` keeps C's NUL slot.

### Remaining blockers
* No element-wise conversion of a C byte buffer to `[char]` / `Vec<char>` in the DSL.
* Environment functions (time, entropy, sleep) need hand-written models; recursion through them is too
  expensive for CBMC at the unwind depth forced by `N = 27` (the bound for buffers and loops is the same
  `N`).
* `main`: `argv` (`&[&str]`, pointer to pointers), I/O.

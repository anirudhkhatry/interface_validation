# libpgn (CRUST-bench) — PGN chess-notation parser

Source: `c/*.c` / `c/*.h` (library + `bin/`); prescribed interface `rust_interface/*.rs`
(`check.rs` for the slice).

**Slice** (`slice/pgn_check_slice.c`, verbatim + `//@ requires`): `pgn_check_t`,
`__pgn_check_from_string`, `pgn_check_from_string` (2 of ~61 library functions; one argument
edge, `pgn_check_from_string` passes `str` and the address of its local `consumed`).

**Excluded**: nearly everything takes NUL-terminated strings and returns Rust enums:
* `piece`, `score`, `annotation`, `metadata`, `moves`, `comments`, `pgn`: `strncmp`,
  `strlen`, string literals (`*_to_string`), `malloc`/`realloc` buffers, nested structs
  with `char *`; RBench uses `enum`s (`PgnPiece`, `PgnScore`, `PgnAnnotation`, ...),
  `String`, `Vec`.
* `pgn_coordinate_file_as_index(char)`: `isupper` (unknown function); Rust `file: char`.
* `utils/cursor.c`: `isspace`, `abort`; `utils/buffer.c`: `realloc`, `char *` buffer
  (RBench `PgnBuffer { buf: String }`).
* `pgn_piece_from_char`: in the C subset, but RBench `impl From<char> for PgnPiece`
  (char and enum).

**Prescribed interface** — VARIANT. RBench: `PgnCheck::__pgn_check_from_string(str: &str,
consumed: &mut usize) -> Self` and `impl From<&str> for PgnCheck`, `PgnCheck` a
`#[repr(i8)]` enum (`Mate = -1, None = 0, Single, Double`). The DSL has neither `&str` nor
enums, so the slice is checked against `fn __pgn_check_from_string(s: &[u8], consumed: &mut
usize) -> i8` and `fn from(s: &[u8]) -> i8` (the enum's discriminant). The original reads up
to the first non-`'+'` byte of a NUL-terminated string; the domain here is 3 readable bytes,
not three leading `'+'` (the C `assert(check <= 2)` would fire; the tool treats `assert` as a
no-op, so the domain must exclude it), and `*consumed < 10^6`.

**Idioms**: accumulating out-parameter (`*consumed += cursor`) → `&mut usize` with
`Post(*consumed)`; C enum → `#[repr(i8)]` Rust enum; `switch` with fall-through-free cases;
caller passes the address of a local accumulator.

## Reference contracts (N = 3)
12 obligations, all valid (10 s); both **validated**. A for `__pgn_check_from_string` is
proved for all sizes with the proposed invariants (`cursor <= 2`, `cursor >= 1 => str[0] ==
'+'`, `cursor >= 2 => str[1] == '+'`, `check == cursor`); B and D stay bounded (exact here:
the slice is 3 bytes).

## Faults
| fault | verdict |
|---|---|
| consumed expected from `Pre` | rejected by A (post-state correspondence) |
| consumed = this call's advance (`Post - Pre`), not the accumulated count | rejected by D |
| only the lead byte passed (`Slice(str, 1)`) | rejected by B (`"++"` vs `"+x"`) |

## Findings
* C bug / interface hazard: `"+++"` makes `check == 3`; with `NDEBUG` the C returns 3, which
  is not a `pgn_check_t` value and has no `PgnCheck` variant (a Rust `#[repr(i8)]` enum
  cannot hold it). The prescribed enum is adequate only on the domain the `assert` enforces.
* Tool gaps: Rust enums (whole project), `&str` / `char`, `isspace`/`isupper`/`abort`
  (unknown library calls), `assert` modelled as a no-op (a failing assert is not an error).
  Native replay of the counterexamples fails to link (`assert` without `<assert.h>`: the
  harness strips includes), so they are "not replayed".

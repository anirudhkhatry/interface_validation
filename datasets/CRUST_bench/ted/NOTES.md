# ted (CRUST-bench) — gap buffer of a terminal text editor

Source: CBench/ted/buffer/gap.{h,c} (10 functions; the project has ~58: `buffer.c` 8, `app/` ~40);
prescribed interface: RBench/ted/src/interfaces/gap.rs (`struct GapBuffer { buffer: Vec<char>,
str_len: usize, gap_len: usize, gap_loc: usize }` with methods).

## Slice (`slice/ted_slice.c`, verbatim + `//@ requires`)
`GapBufferBackSpace`, `GapBufferCharAt`, `GapBufferMoveGap` (3 functions, no edges). The
precondition is the gap-buffer invariant stated in gap.h: `0 <= gap_loc <= str_len`,
`gap_len >= 0`, `buffer` holds `str_len + gap_len` chars; `CharAt` also gets `i >= 0`.

| C | Rust (prescribed) | mapping |
|---|---|---|
| `GapBuffer *instance` | `&mut self` / `&self` (free functions, self named `instance`) | `GapBuffer { buffer: VecView((*instance).buffer, (str_len + gap_len) as usize), str_len: str_len as usize, ... }`, post `Post(...)` |
| `int` fields / `int i` / `int location` | `usize` | `as usize` (non-negative by the invariant / precondition) |
| `char` element / `char` result | Rust `char` | **normalised to `i8`** (`Vec<i8>`, `-> i8`): the DSL has no `char` type |

## Excluded
* `resizeBuffer`, `GapBufferInsertChar` (calls `resizeBuffer`), `GapBufferSplit`,
  `CreateGapBuffer`, `CreateGapBufferFromString`, `DestroyGapBuffer`, `GapBufferGetString`:
  `malloc` of a new buffer stored into the input's pointer field (the same unsupported
  construct as `MoveGap`, below), struct pointers returned, `strlen`, a NUL-terminated `char *`
  result (`-> String`), `free` of the input.
* `buffer.c` (`TextBuffer` holds `GapBuffer **lines`: pointer to pointers; `FILE *`), `app/`
  (terminal I/O, ncurses-style drawing).

## Prescribed interface, normalisation
Rust `char` (a Unicode scalar, 32 bits) for C `char` (8 bits) is a representation change the DSL
cannot express (no `char` type); written `i8`. The `Vec<char>` buffer's length is taken as the
C capacity `str_len + gap_len` (its gap cells are part of the Rust value).

## Reference contracts (N = 3)
15 obligations: 11 valid, **4 unsupported** (5 s). `GapBufferBackSpace`, `GapBufferCharAt`
validated; `GapBufferMoveGap` **inconclusive**: `unsupported: assignment of a pointer to another
block into input field instance.buffer` (it `malloc`s a new buffer, copies, frees the old one
and stores the new pointer into `instance->buffer`).

## Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| backspace: post-state from `Pre` | **rejected A** |
| backspace: Rust `gap_len` copied from `str_len` | accepted — `gap_len = len(buffer) - str_len` is recomputable from the Vec length, so nothing is lost (information-preserving) |
| char_at: Rust buffer covers only the first `str_len` cells | **rejected B** (characters after the gap are stored at index `i + gap_len >= str_len`) |
| char_at: index passed one-based | accepted (information-preserving) |

## Findings
* **Interface**: `move_gap(&mut self, location: usize)` — the C takes `int location` and
  clamps negative values to 0 (documented in gap.h). The Rust `usize` cannot carry a negative
  location, so the clamp-to-start behaviour is unreachable; a C caller passing `-1` maps to a huge
  usize, which the Rust clamps to `str_len` (the *end*) — the opposite end. Not checked (MoveGap
  unsupported), found by reading.
* **Interface**: `char_at(&self, i: usize) -> char` — the C returns `'\0'` for a NULL instance,
  an empty string or an out-of-range index; Rust's `&self` excludes NULL and `char` keeps `'\0'`
  as an in-band sentinel (a NUL stored in the text is indistinguishable from "out of range").
* C: `GapBufferInsertChar` declares a local `int errno;`, which with `<errno.h>` expands to a
  declaration of `__errno_location` and makes the error code go through the global errno
  (works by accident).
* Tool gaps: pointer fields re-pointed to a fresh block (`instance->buffer = new_buffer`)
  unsupported (also blocks InsertChar/resizeBuffer); no Rust `char` type.

# file2str (CRUST-bench) — read a whole file into a string: nothing in scope

Source: `CBench/file2str/file2str.{c,h}` (`c/`); prescribed interface: `RBench/file2str/src/interfaces/file2str.rs`
(`rust_interface/`). No slice, no `migration.json`, no contracts.

**Excluded (both C functions)**
* `file2strl(const char *path, unsigned int *file_len_out)`: `fopen`/`fseek`/`ftell`/`fread`/`fclose`, `fprintf`
  to `stderr`, a NUL-terminated `path` string, `malloc(file_len + 1)` of a run-time size read from the file system.
  Blocking constructs: file I/O, strings (`const char *` path), `long` results of library calls.
* `file2str(const char *path)`: calls `file2strl(path, NULL)` — same constructs.
The checker has no model of the file system (I/O is ignored), so the only effect of these functions cannot be
represented.

**Prescribed interface**: `fn file2strl(path: &str, len: &mut u32) -> Option<String>`,
`fn file2str(path: &str) -> Option<String>` (`&str` / `String` are out of the DSL's scope).

## Findings (by reading; not checkable)
* **Interface**: the C `file_len_out` is optional (`if (file_len_out)`, and `file2str` passes `NULL`), the Rust
  `len: &mut u32` is mandatory — fine for `file2str` (it calls a Rust helper), but the NULL case of the C API has no
  Rust counterpart. The C reports `file_len + 1` (counting the added NUL terminator) in `*len`; a Rust `String`
  has no terminator, so a faithful port must report `contents.len() + 1`, which is surprising.
* **Interface**: the C reads arbitrary bytes (`"rb"`); `String` requires UTF-8, so binary or Latin-1 files that the C
  returns cannot be returned by the prescribed Rust signature (`Vec<u8>` would be faithful).
* **C bugs**: the file length is a `long` stored into an `unsigned int` (truncation above 4 GiB); `fread(contents,
  file_len, 1, file)` with `file_len == 0` returns 0 and leaves `ferror` clear (fine), but the success check
  `bytes_read == 0 && ferror(file)` accepts a short read.
* Tool gaps: file I/O, strings.

## CBMC back end (wave 3)

**Slice / functions.** No slice: `migration.json` lists the real `c/file2str.h`, `c/file2str.c` plus
`c/env_model.c`, `"backend": "cbmc"`, `N = 3`, `"functions": ["file2strl", "file2str"]` (2/2 C functions),
both entry points. `c/env_model.c` is an *environment model*, not project code: CBMC's own stdio models are kept
for `fopen`/`fseek`/`ferror`/`fclose`/`fprintf`, but two are replaced because they are wrong for this code:
* CBMC's `ftell` returns any `long`, including `LONG_MAX`, so `file_len + 1` overflows (first run: A refuted
  with "arithmetic overflow on signed +" — a file of `LONG_MAX` bytes cannot exist). The model returns `-1` or a
  size `0..6` (files bounded like every other input).
* CBMC's `fread` model divides by `size`, so `fread(contents, 0, 1, f)` (an empty file) is a division by zero
  *inside the model*, which the checker attributes to the C (second run). C defines that call (returns 0). The
  model writes nondet bytes into `size * nmemb` bytes and returns a count `<= nmemb`.

**Prescribed interface normalisations.** None: the RBench signatures are used verbatim
(`fn file2strl(path: &str, len: &mut u32) -> Option<String>`, `fn file2str(path: &str) -> Option<String>`).
* `path`: `CStr(path)`.
* `file2strl` result: `Post(OptionIf(NonNull(Return), StrN(Return, *file_len_out - 1)))` — the file's bytes; the C
  stores `file_len + 1` (it counts the NUL it appends) in `*file_len_out`. `StrN`, not `CStr`: a Rust `String`
  carries its length, so embedded NUL bytes are part of it.
* `file2str` result: `OptionIf(NonNull(Return), CStr(Return))` — the C API returns no length, so only the bytes up
  to the first NUL are observable.
* `len: &mut u32` is mandatory in Rust; the C pointer is optional, so `requires` has `ValidRegion(file_len_out, 1)`
  (the NULL case, used by `file2str`, has no Rust counterpart; `file2str` is mapped on its own).
* `NullOr(Return, CStr(Return))` was the first choice; it is refuted spuriously (tool bug, below), so the
  equivalent `OptionIf(NonNull(Return), ...)` is used.

**Reference contracts** (`reference/contracts.json`): A passes for both (bounded: `path` ≤ 3 bytes, files ≤ 6
bytes; no CBMC proof because the `fread` model loops), the argument edge `file2str.path -> file2strl.path` passes,
**B is refuted for both** (2 counterexamples), D unsupported (observation `ret` is a `char *`: pointers compare
only within one run). Statuses: `file2strl` falsified, `file2str` falsified.
* The B counterexamples are explained, not C bugs: the same `path` (`""`) gives `None` in one run and `Some("")`
  (or a different length) in the other, because the file system is an input that neither the C nor the Rust
  signature exposes (CBMC's `fopen`/`fread` results are independent per call). Check B's premise (the function is
  determined by its arguments) does not hold for I/O functions; a deterministic file-system model would be needed
  to check B meaningfully.

**Faults** (`reference/faults.json`): 4/4 rejected, all by A — `len` from `Pre` (post-state correspondence),
always `Some` (NULL read through `StrN`), `ValidRegion(file_len_out, 1)` dropped (α reads `*NULL`), `file2str`'s
string read one byte past the NUL (out of the `file_len + 1` block).

**Findings.**
* Interface: `file2str` (C) truncates at an embedded NUL, while the Rust `String` keeps the whole file; the
  `Option<String>` result cannot hold non-UTF-8 files the C returns (`"rb"`); `*len` is `file_len + 1`.
* C: `long file_len` is stored into `unsigned int` (truncation above 4 GiB); a short `fread` is accepted.
  Neither is visible within the bound.
* Tool: `NullOr(p, e)` on CBMC does not guard the validity side conditions of `e` by `p != NULL`
  (`translate_ext.py`: the `CStr(Return)` validity goal is emitted with guard `1`), so a correct contract is
  refuted when the C returns NULL. Workaround `OptionIf(NonNull(p), e)`.
* Tool: undefined behaviour inside CBMC's own library models (`<builtin-library-fread>`) is reported as the C's.

**Remaining blockers.** No deterministic model of the file system (check B); `char *` observations for D.

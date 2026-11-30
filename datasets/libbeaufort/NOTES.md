# libbeaufort (CRUST-bench) — Beaufort cipher over a tableau — NO in-scope slice

Source: `CBench/libbeaufort/src/{encrypt,decrypt,tableau}.c` (3 public functions + 3 copies of a
static `ssize` strlen helper; `main.c` is a CLI). Prescribed interface:
`RBench/libbeaufort/src/interfaces/{encrypt,decrypt,tableau}.rs`. Files copied to `c/`,
`rust_interface/`. No `migration.json` / contracts.

## Why nothing is in scope
* `beaufort_tableau(const char *alpha) -> char **`: allocates an array of row pointers
  (`calloc(size + 1, sizeof(char *))`, then one `calloc` per row) — pointers to pointers; the
  alphabet is NUL-terminated (`ssize` = strlen). Rust: `fn beaufort_tableau(alpha: &str) -> Vec<Vec<u8>>`.
* `beaufort_encrypt` / `beaufort_decrypt(const char *src, const char *key, char **mat) -> char *`:
  NUL-terminated `src` / `key`, the tableau as `char **` (row pointers), the default tableau built
  from the string literal `BEAUFORT_ALPHA` when `mat == NULL`; result is a fresh NUL-terminated
  string. Rust: `(src: &[u8], key: &[u8], mat: &[&[u8]]) -> Vec<u8>` (`&[&[u8]]` is a slice of
  slices — not in the DSL either).
* `ssize`: in the subset (a NUL scan over `const char *`) but has no Rust counterpart.

## Findings
* **C bug (natively confirmed):** an empty key gives `ksize == 0` and `key[(j++) % ksize]` divides by
  zero as soon as `src` contains a character of the alphabet:
  `beaufort_encrypt("abc", "", NULL)` dies with SIGFPE (same code in `beaufort_decrypt`). The Rust
  `key: &[u8]` admits the empty slice, so a contract would need `requires` key non-empty (or the
  Rust side must choose a behaviour).
* The default tableau built when `mat == NULL` is never freed (leak per call); the prescribed Rust
  signatures take `mat: &[&[u8]]` (non-optional), so the NULL-means-default behaviour of the C API
  is not expressible in the prescribed interface.
* Tool gaps: pointers to pointers (`char **`) — 3 functions; NUL-terminated strings / string
  literals — 3 functions; slices of slices on the Rust side.

## CBMC back end (wave 3)

Run: `SEMADAPT_CBMC_MEM_MB=6000 PYTHONPATH=. python3 eval/crust_status.py --jobs 1 --out /tmp/w3_3 datasets/libbeaufort`
(2010 s for reference + 3 faults; `"cbmc": {"unwind": 66}`, default 120 s per CBMC run: the default alphabet has 62 characters, so the
tableau loops run 62 times; with a smaller unwind every path is cut and nothing is reachable).

**Slice / functions.** No slice. Sources `c/beaufort.h` and `wrap/beaufort_default.c`, a harness unit that
includes the three real files verbatim:
1. the harness compiles all sources as one translation unit, and `tableau.c`, `encrypt.c`, `decrypt.c`
   each define `static size_t ssize(const char *)` (CBMC: "function body 'ssize' defined twice"); the unit
   includes each file under `#define ssize ssize_<file>`;
2. the prescribed `mat: &[&[u8]]` is not expressible (no slice of slices in the DSL; the CBMC harness
   does not generate `char **` inputs), so the checked functions are wrappers
   `beaufort_encrypt_default(src, key)` / `beaufort_decrypt_default(src, key)` calling the real functions
   with `mat = NULL` — the library's documented default tableau built from `BEAUFORT_ALPHA`.
`N = 3` (strings of at most 2 characters + NUL).

**Prescribed interface normalisations.** `fn beaufort_encrypt(src: &[u8], key: &[u8], mat: &[&[u8]]) -> Vec<u8>` →
`fn beaufort_encrypt(src: &[u8], key: &[u8]) -> Vec<i8>` (same for decrypt): `mat` fixed to the default
tableau (above); the result `Vec<i8>` because the C result is `char *` and the DSL has no element cast on
`Vec` (`Slice(..) as &[u8]` exists only for slices); `src`, `key` as `Slice(p, Len(CStr(p))) as &[u8]`
(bytes before the NUL). `requires`: `Len(CStr(key)) >= 1` — the C divides by `ksize` (see findings).
`beaufort_tableau(alpha: &str) -> Vec<Vec<u8>>` has no contract (no nested sequences).

**Reference contracts.** Both **inconclusive** at the tool's default limits (obligations: 3 valid, 5
timeout): type checks and `beaufort_encrypt` non-vacuity valid; encrypt's undefined-behaviour run, decrypt's
non-vacuity / A semantics and both B harnesses time out (120 s) or exceed 6 GB. With `N = 2` the same
(515 s, all CBMC runs time out). A diagnostic run with a 300 s limit (not the reference configuration)
**falsified `beaufort_encrypt_default`** on check A: "C execution is undefined (dereference failure: pointer
outside object bounds in mat[y][x] in beaufort_encrypt, encrypt.c:53)" — the consequence of the tableau
overflow below; decrypt still ran out of memory after 298 s.

**Faults** (`reference/faults.json`, 1/3 rejected):

| fault | verdict |
|---|---|
| encrypt: plaintext slice one byte short (`Len(CStr(src)) - 1`) | REJECTED A ("Slice(src, Len(CStr(src)) - 1) must lie inside a valid region": for the empty string the `usize` length wraps) |
| decrypt: result read from the pre-state (`Pre` instead of `Post`) | undecided (the A harness times out before the β read is checked) |
| encrypt: `src` and `key` swapped in α | accepted (information-preserving: both strings are still passed; within the bound A/B time out anyway) |

**Findings.**
* **C bug (CBMC + confirmed natively with gcc + ASan):** `beaufort_tableau` allocates each row with
  `calloc(size, sizeof(char))` and then writes the terminator `mat[y][x] = '\0'` with `x == size`, one byte
  past the row (tableau.c:40, "heap-buffer-overflow ... 0 bytes to the right of 62-byte region"). Every
  `beaufort_encrypt` / `beaufort_decrypt` call with `mat == NULL` builds this tableau, so the default API
  is undefined on **every** input; the rows are then not NUL-terminated inside their objects, and
  `ssize(mat[0])` (the row length `rsize`) reads past them. CBMC reports it at the first out-of-bounds read
  it reaches in encrypt (`mat[y][x]`, encrypt.c:53: "dereference failure: pointer outside object bounds").
  Fix: `calloc(size + 1, sizeof(char))`.
* **C bug (native UBSan, as before):** empty key → `key[(j++) % ksize]` divides by zero (encrypt.c:65; also
  with a well-formed user tableau). The reference `requires` keeps the key non-empty; RBench's `key: &[u8]`
  admits `&[]`.
* The default tableau is leaked on every call; `mat == NULL` meaning "default" is not expressible in the
  prescribed (non-optional) `mat`.

**Remaining blockers.** `char **` inputs (harness) and slices of slices (DSL): `mat`, `beaufort_tableau`;
D-entry cannot observe a returned `char *` (no entry points declared, so statuses rest on A and B);
CBMC cost of the 62×62 default tableau (unwind 66).

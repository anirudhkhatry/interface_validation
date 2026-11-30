# fs_c (CRUST-bench) — file-system convenience wrappers — NOTHING IN SCOPE

Source: `c/fs.c`, `c/fs.h`; prescribed interface: `rust_interface/fs.rs`.

**Slice**: none (0 of 25 C functions). No `migration.json` / reference contracts.

Every function is a thin wrapper around libc I/O on paths or `FILE*`, which is outside the
modelled subset on both sides:

| construct | functions |
|---|---|
| path strings (`const char*`, NUL-terminated; Rust `&str`) | `fs_error` (also `sprintf`, `perror`), `fs_open`, `fs_rename`, `fs_stat`, `fs_lstat`, `fs_truncate`, `fs_chown`, `fs_lchown`, `fs_size`, `fs_read`, `fs_nread`, `fs_write` (`strlen`), `fs_nwrite`, `fs_mkdir`, `fs_rmdir`, `fs_exists` |
| `FILE*` streams / file descriptors (`fopen`, `fclose`, `fileno`, `fseek`, `ftell`, `rewind`, `fread`, `fwrite`, `ftruncate`, `fchown`; Rust `OwnedFd`) | `fs_close`, `fs_fstat`, `fs_ftruncate`, `fs_fchown`, `fs_fsize`, `fs_fread`, `fs_fnread`, `fs_fwrite`, `fs_fnwrite` |
| `struct stat` (system type; Rust `fs::Metadata`) | `fs_stat`, `fs_fstat`, `fs_lstat`, `fs_exists` |
| results as `std::io::Result<..>` built from `errno` | all `Result`-returning Rust functions |

The only pure computation, `fs_fnread`'s `buffer[n] = '\0'` after `fread`, depends on the
I/O result. Even `fs_exists` (an `int` from `stat`) has no in-subset meaning: its value is the
file system's.

## Findings
- Interface observations (not checked): `fs_size` returns `-1` as `size_t` (`SIZE_MAX`) when the
  file cannot be opened, while RBench returns `Result<u64>` (an `Err`); `fs_exists` returns
  `stat`'s status (0 = exists) while RBench returns `bool` (presumably `true` = exists, i.e. the
  inverse truth value of the C `int`); `fs_nread`/`fs_ftruncate` take `int len` in C and `u64` in
  Rust (negative lengths are not representable).
- Tool gap: libc I/O and strings (whole project).

## CBMC back end (wave 3)

Run: `SEMADAPT_CBMC_MEM_MB=6000 PYTHONPATH=. python3 eval/crust_status.py --jobs 1 --out /tmp/w3_7 datasets/fs_c` (24 s).

**Slice / functions.** `c/fs.c` itself cannot be listed: project loading still parses `sources` with cfront
(includes blanked, fixed prelude), which does not know `uid_t` / `mode_t` (`C parse error: … before: uid`).
`slice/fs_slice.c` copies 7 functions **verbatim** (`fs_open`, `fs_close`, `fs_size`, `fs_fnwrite`, `fs_nwrite`,
`fs_write`, `fs_exists`) under the real system headers (CBMC includes them as they are); `"functions":
["fs_exists", "fs_size", "fs_write"]` (3 of 25 C functions), `N = 3`.

**Prescribed interface normalisations**: `path: &str` = `CStr(path)`; `std::io::Result<T>` → `Result<T, ()>`
(`io::Error` not expressible); `fs_write(path, data: &[u8])` with `data = Slice(buffer, Len(CStr(buffer))) as &[u8]`
(C uses `strlen`); `fs_exists -> bool` = `Return == 0` (C returns `stat`'s status, 0 = exists).

**Reference contracts**: 12 findings — 8 valid, 2 counterexample, 2 unsupported.
* `fs_size`, `fs_write`: A valid (bounded: `CStr` has no loop-free encoding for proofs), **B counterexample →
  falsified**. This is *not* a C bug and not a contract mistake: CBMC's `fopen` / `ftell` / `fwrite` models return
  nondeterministic results, so two runs on the same path (and data) give different results. The file system is an
  implicit input that neither the contract language nor the harness models; any I/O wrapper "is not a function of
  its arguments". Read the statuses as "outside the method", not as findings.
* `fs_exists`: inconclusive — "the C calls stat, which has no body" (A and B).

**Faults**: 1 / 3 rejected — `fs_write` data one byte short (`Len(CStr(buffer)) - 1`): REJECTED A (wraps on the
empty string); `fs_exists` polarity (`Return != 0`): undecided (stat has no body); `fs_size` failure not mapped
(`Ok(Return as u64)`): accepted (B already fails on the reference, nothing new).

**Findings** (by reading; the checker cannot reach them): `fs_size` returns `(size_t)-1` both when `fopen` fails
and when `ftell` fails, a value a real file could in principle not have but that RBench's `Result<u64>` must turn
into `Err`; `fs_write` passes `strlen(buffer)` (`size_t`) as `int len` (strings ≥ 2 GiB truncate / go negative,
then `fwrite` gets a huge `size_t`); `fs_fnread` writes `buffer[n]` after `malloc(len + 1)` without a NULL check;
`fs_exists` truth value is inverted with respect to RBench's `bool`.

**Remaining blockers**: libc I/O / the file system as an implicit input (all 25 functions); `stat`, `chown`,
`truncate`, `mkdir`, `rename` have no CBMC body; `FILE *` / `OwnedFd` / `fs::Metadata` have no DSL counterpart;
cfront still gates project loading (system typedefs).

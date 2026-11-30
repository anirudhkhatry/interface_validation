# mdb (CRUST-bench) — file-backed key/value store; nothing in scope

Source: CBench/mdb (`mdb.c`, `mdb.h`, copied to `c/`); prescribed interface: RBench/mdb/src/interfaces/mdb.rs
(`rust_interface/`).

## Slice
None (0 of 26 C functions: 9 public, 17 static). No `migration.json` / `reference/`.

## Excluded (blocking constructs)
| C | RBench | blocking construct(s) |
|---|---|---|
| `mdb_open`, `mdb_create`, `mdb_close` | `Mdb::open/create<P: AsRef<Path>>`, `close` | `FILE*` (`fopen`, `fclose`), `snprintf` into the mutable global `static char pathbuf[4096]`, `mdb_t` = `void*` handle, `mdb_t *` out-handle (pointer to `void*`) |
| `mdb_read/write/delete`, `mdb_index_size`, `mdb_data_size` | `Mdb::read/write/delete`, `index_size/data_size -> Result<u64>` | file I/O (`fseek`/`fread`/`fwrite`/`ftell`), `const char*` keys and values (`strlen`), `void*` handle |
| `mdb_get_options` | `get_options(&self) -> &MdbOptions` | `void*` handle cast to `mdb_int_t*`; struct with a `char *db_name` field (RBench `String`) |
| 13 static record helpers (`mdb_read_bucket` ... `mdb_data_free`) | private `Mdb` methods | file I/O; `mdb_index_t` with a zero-length array `char key[0]` (GNU flexible array) |
| `mdb_status(code, desc)` | `fn mdb_status() -> Result<MdbStatus>` | `const char*` field (string literals); and the RBench signature has **no parameters** |
| `mdb_alloc`, `mdb_free` | `fn alloc() -> Result<()>`, `fn free() -> Result<()>` | `malloc` of a struct holding `FILE*` and `char*` fields, `fclose` |
| `mdb_hash(const char *key)` | `fn hash(&self, key: &str) -> u32` | NUL-terminated string scan (`*key != '\0'`) with no length; `&str` |

`mdb_hash` is the only computation without I/O; it would be in scope with a length-bounded string model
(`requires valid(key, n) && key[n-1] == 0`) and `&str` -> `&[u8]`, neither of which the C subset / DSL has.

## Findings (from reading)
* **Semantic divergence a Rust port would introduce**: `mdb_hash` adds `(uint32_t)*key` where `*key` is a
  (signed) `char`, so bytes >= 0x80 are sign-extended (`0xFFFFFF80..`). Over `&str` bytes (`u8`) the natural Rust
  port hashes non-ASCII keys differently, so databases written by the C and read by the Rust would not find
  non-ASCII keys.
* **Interface problems**: `mdb_status()` and `alloc()` / `free()` take no arguments in RBench (C: code + description,
  and the `mdb_int_t*` to free); RBench `DB_NAME_MAX = 128` vs C `UINT8_MAX` (255); `Result<T, MdbError>` replaces the
  C status struct `{ code, desc }`, and several C codes (`MDB_ERR_LOGIC`, `MDB_ERR_FLUSH`, `MDB_ERR_SEEK`,
  `MDB_ERR_CRITICAL`, ...) have no `MdbError` variant (only `Io`, `AllocationFailed`, `BufferSizeTooSmall`,
  `KeyNotFound`, `KeySizeTooLarge`, `ValueSizeTooLarge`), so the error mapping is lossy.
* Tool gaps: `FILE*` I/O (25/26 functions), strings, `void*` handles / pointers to pointers, mutable global buffer,
  flexible array members.

## CBMC back end (wave 3)

**Slice / functions.** 2 of 26 C functions: `mdb_hash`, `mdb_status` (`"backend": "cbmc"`, `N = 4`). First run on the
real `c/mdb.h` + `c/mdb.c` (`"functions"` selecting the two): A, D pass for `mdb_hash`, but **every two-run
refutation is inconclusive** — "the program has mutable globals (pathbuf) that the second run sees after the
first" — although neither function reaches `pathbuf` (written by `mdb_open` / `mdb_create` only). Even the fault
"only the first key byte" was then accepted. So `migration.json` now uses `slice/mdb_slice.c`: the two function
bodies copied verbatim, with the real `c/mdb.h`.

Not checked (24): the 13 record helpers and `mdb_open/create/read/write/delete/close/index_size/data_size`
(all `FILE *` I/O through `mdb_int_t`, whose file contents the signatures do not expose — the same B
non-determinism as file2str — plus `void *` / `void **` handles: the harness generates no `void *` /
pointer-to-pointer inputs); `mdb_get_options(void *handle)` (`void *` input; `char *db_name` → `String`);
`mdb_alloc` / `mdb_free` (RBench `alloc() -> Result<()>` / `free() -> Result<()>`, no arguments, payload `MdbError`).

**Prescribed interface normalisations.**
* `mdb_hash`: prescribed `fn hash(&self, key: &str) -> u32`, written `fn hash(key: &str) -> u32` (the receiver is
  dropped: the C has no database argument and reads none). `key` = `CStr(key)`.
* `mdb_status`: prescribed `fn mdb_status() -> Result<MdbStatus>`, written `fn mdb_status() -> MdbStatus` with
  `struct MdbStatus { code: u8, desc: String }` (`Result<_, MdbError>` has a payload enum; the C cannot fail, so
  only the `Ok` value). β = `MdbStatus { code: Return.code, desc: CStr(Return.desc) }`; `requires NonNull(desc)`
  (the C passes `NULL` with `MDB_OK`; a `String` cannot be NULL).

**Reference contracts** (`reference/contracts.json`): `mdb_hash` **validated** (A, B, D pass, bounded: keys of
≤ 3 bytes; no CBMC proof: `CStr` has no loop-free encoding); `mdb_status` **falsified** by B: with no Rust
argument, `(code 254, "")` and `(code 255, "")` give equal α and different results. This is the RBench interface
problem noted above (the prescribed `mdb_status()` has no parameters), now refuted by CBMC; D for `mdb_status` is
unsupported (the observed `mdb_status_t` has a pointer field).

**Faults** (`reference/faults.json`): 3/3 rejected — only the first key byte passed (`StrN(key, 1)`, B: the first
byte is multiplied by `i = 0`, so the hash depends only on the others), key without its first byte
(`CStr(Offset(key, 1))`, A: reads past the NUL of `""`), result narrowed to `u16` (A, prescribed signature).

**Findings.**
* Port divergence, confirmed natively (gcc, UBSan clean): `mdb_hash("a\x80")` is `4294967168` in C
  (`(uint32_t)*key` sign-extends the signed `char` 0x80), `128` for a Rust port over `&str` bytes (`u8`).
  Not a contract failure: the contract maps the C hash as it is; any Rust implementation must reproduce the
  sign extension to read databases written by the C.
* Interface: `mdb_status()` without parameters (refuted by B, above).
* Tool: the mutable-globals rule for two-run harnesses is program-wide, not per reachable function.

**Remaining blockers.** `FILE *` I/O (no deterministic file model), `void *` / `void **` inputs, flexible array member
`char key[0]`, payload enums (`MdbError`, `Result`), `alloca`.

# VaultSync (CRUST-bench) — toy version-control system: nothing in scope

Source: `CBench/VaultSync/{src,include}` (`c/`, ~41 functions in `src/`); prescribed interface:
`RBench/VaultSync/src/interfaces/{vm,hashing,logger,main}.rs` (`rust_interface/`). No slice, no `migration.json`,
no contracts.

**Excluded (all functions) — blocking constructs**
* **strings**: every API is about paths and hashes (`const char *`, `strcpy`/`strcat`/`strcmp`/`strlen`,
  `sprintf`); `struct key_value` holds `char path[1024]` etc.; Rust uses `&str`/`String`/`Path`.
* **file system / I/O**: `fopen`/`fgets`/`fprintf`, `opendir`/`readdir`, `mkdir`, `remove`; `time()`; the CLI.
* **external crypto**: OpenSSL `SHA256_*`, `RAND_bytes` (`generate_hash`, `generate_random_data`).
* **varargs**: `make_string(char *dest, const char *src, ...)`, `logger`.
* **pointers to pointers**: `is_contains(char **arr, ...)`, `track_changes(int n, char const *paths[])`.
* linked lists of heap nodes (`struct file_node *next`, `struct key_value *next` chains in `hash_map.table[10]`).
The integer-only candidates have no RBench counterpart: `hash(const char *)` (string), `init_hash_map` (array of
pointers; Rust uses `std::collections::HashMap`).

**Prescribed interface**: `vm.rs` (`init_repo(author: &Author) -> Result<Repository, String>`, `add_changes`,
`make_commit`, `rollback`, `load_commit`, ... over `HashMap<String, RepoValue>`), `hashing.rs`
(`generate_random_data(buffer: &mut [u8])`, `generate_hash(data: &[u8], hash: &mut [u8])`), `logger.rs`, `main.rs`.

## Findings (by reading; not checkable)
* **C bugs**: `is_contains` never advances `arr` (infinite loop when the first element is non-NULL) and returns 1 when
  `strcmp` is *non-zero* (inverted test); `generate_random_data` writes `word[length]` (one past a `length`-byte
  buffer: `create_hash` passes `RANDOM_SIZE` for a `char[RANDOM_SIZE]`); `create_hash` hashes `HASH_LEN` bytes of a
  `RANDOM_SIZE` buffer; `create_file` passes user content as a `fprintf` format string.
* **Interface**: `generate_random_data(buffer: &mut [u8])` drops the C NUL terminator (fine) but the C also maps bytes
  into an alphanumeric charset — not visible in the signature; `generate_hash(data, hash)` loses the C `length`
  argument (taken from the slice: fine).
* Tool gaps: strings, file I/O, external libraries, varargs, pointers to pointers, linked lists.

## CBMC back end (wave 3)

### Slice / functions
`slice/hashing_slice.c`: `generate_random_data` verbatim from `c/src/crypto/hashing.c`, plus a model of
OpenSSL's `RAND_bytes` (fills `buf[0..num)` with arbitrary bytes, returns 1 or 0 arbitrarily). The real
`hashing.c` cannot be a source: the project loader (cfront) must parse every source and rejects
`<openssl/sha.h>`'s `SHA256_CTX` (system headers stripped); and without a body for `RAND_bytes` CBMC would
make every check calling it inconclusive. `"backend": "cbmc"`, `N = 3`, `"functions": ["generate_random_data"]`.
1 of ~41 C functions; it is the only RBench function whose C is not file I/O / OpenSSL / `time()`:
`generate_hash` is SHA-256 (OpenSSL, not modelled: a stub would not be the C), every `vm.rs` function is
file-system / `HashMap<String, RepoValue>` over I/O.

### Prescribed interface normalisations
`generate_random_data(buffer: &mut [u8])` is written `&mut [i8]`: the C buffer is `char *` (signed on
x86-64, same bytes) and `SliceMut(...)` has no reinterpreting cast (`Slice(p, n) as &[u8]` exists only for
shared slices). `buffer.len()` = the C `length`.

### Reference contracts (`reference/contracts.json`, 4 s)
`requires length in 0..=3, ValidRegion(word, length)`, `alpha.buffer = SliceMut(word, length)`,
`beta_post.buffer = Post(SliceMut(word, length))`.
Obligations: 2 valid, 1 **counterexample**; `generate_random_data` **falsified**:
A "D excludes undefined behaviour": `word[length] = '\0'` writes one byte past a `length`-byte buffer
(`hashing_slice.c:33`). **Confirmed natively** (gcc ASan: heap-buffer-overflow, WRITE of size 1, buffer of
3 bytes, `length = 3`). The real caller has the same bug: `create_hash` passes `char random_data[RANDOM_SIZE]`
with `length = RANDOM_SIZE` (stack overflow by one byte).
Experiment (not the reference): with `ValidRegion(word, length + 1)` (the C's own convention) A passes and
B is refuted — "the target function cannot exist": the result is random (two runs on equal inputs differ).
That is inherent to the Rust signature (no RNG state in it), not a mapping error.

### Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| buffer includes the NUL slot (`SliceMut(word, length + 1)`) | rejected by A (alpha reads outside `D`) |
| filled buffer from the pre-state (`Pre` instead of `Post`) | rejected by A (structural: beta_post must read Post) |
| buffer one byte short (`length - 1`) | **accepted**: the reference already fails A on undefined behaviour, so B never runs |

### Findings
* C bug (confirmed natively): one-byte overflow in `generate_random_data` (and in its caller `create_hash`).
* Interface: the Rust signature drops the C NUL terminator (consistent with the bug fix) and hides that the
  bytes are drawn from a 62-character alphabet; the function is non-deterministic, so check B refutes any
  contract once the overflow is excluded.
* Earlier findings by reading (`is_contains` infinite loop / inverted test, `create_file` format string) remain
  unchecked: no RBench counterpart.

### Remaining blockers
OpenSSL (`SHA256_*`), file system (`fopen`, `opendir`, `mkdir`), `time()`, varargs (`make_string`, `logger`),
`char **` parameters (`is_contains`; the CBMC harness does not generate `char **` inputs yet), and the project
loader parsing every source with cfront (OpenSSL types, `<dirent.h>`).

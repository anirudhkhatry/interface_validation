# Phills_DHT (CRUST-bench) — nothing in scope

Source: CBench/Phills_DHT/src (`dht.c`, `dht.h`, copied to `c/`); prescribed interface:
RBench/Phills_DHT/src/interfaces/dht.rs (`rust_interface/`).

## Slice
None (0 of 8 C functions). No `migration.json` / `reference/`.

## Excluded (blocking constructs)
All eight functions operate on three **mutable globals** (`void **hash_table`, `unsigned lower_bound`,
`unsigned upper_bound`); RBench turns them into the fields of `HASHTABLE<T>` and the functions into methods on
`&self` / `&mut self`:
| C | RBench | blocking construct(s) |
|---|---|---|
| `dht_init()` | `fn dht_init() -> HASHTABLE<T>` | writes the globals |
| `dht_is_initialised()` | `fn dht_is_initialised(&self) -> bool` | reads a global pointer |
| `dht_get_lower_bound/upper_bound/size()` | `fn ..(&self) -> u32` | globals (+ `assert`) |
| `dht_init_table(lo, hi, migrate)` | `fn dht_init_table(&mut self, u32, u32, bool) -> bool` | globals, `void **` (pointer to pointer: array of `void*`), `malloc`/`free`, `syslog`, `printf` |
| `dht_read(location)` | `fn dht_read(&self, location: u32) -> &Option<T>` | globals, `void*` result |
| `dht_write(location, void* data)` | `fn dht_write(&mut self, location: u32, data: T)` | globals, `void*` payload, `syslog` |

A rewrite that passes the globals as a struct pointer would not be the verbatim C, so nothing is sliced.
Even then, the DSL has no generic type parameter `T`, no `Vec<Option<T>>` of opaque payloads and no `&self`
receivers, and `void*` payloads map onto an uninterpreted `T`.

## Findings (from reading)
* **C bug**: `dht_init_table` checks `((size_t)new_hash_table) == -1` for a failed `malloc`; `malloc` returns
  `NULL`, so the failure branch is dead and a failed allocation is dereferenced in the initialisation loop.
* **Interface problems**: RBench stores the bounds as `lower_bound: i32, higher_bound: i32` while C (and RBench's own
  getters) use `unsigned int` / `u32`, so bounds `>= 2^31` cannot be represented in the struct; the field is named
  `higher_bound` vs C `upper_bound`. `dht_read` returns `&Option<T>` (a borrow) where C returns the stored pointer
  value.
* Tool gaps: mutable globals (8/8 functions), pointers to pointers (`void **`), `void*` payloads, I/O (`syslog`,
  `printf`), generic `T`.

## CBMC back end (wave 3)

### Slice / functions
`migration.json` sources: the unchanged `c/dht.h`, `c/dht.c` and `wrap/dht_state.c` (one translation unit). The
wrappers turn the three mutable globals into an explicit state `struct dht_st { uintptr_t *table; unsigned
lower_bound, upper_bound; }` (RBench's `HASHTABLE<T>` receiver): install `*st` as the globals, call the real
function, copy the globals back. `dht_init_st()` returns the state by value (RBench `dht_init() -> HASHTABLE<T>`).
`syslog` gets an empty body in the wrapper file (environment model; CBMC has none, and an unmodelled call makes a
harness undecided); `printf` / `malloc` / `free` are CBMC's models. `"backend": "cbmc"`, `N = 3`,
`"cbmc": {"proofs": false}` (the unbounded-proof stage only added errors here, below, and doubled the run time).
Checked: all 8 C functions (through 8 wrappers).

### Prescribed interface normalisations
* `&self` / `&mut self` -> `self_: &HASHTABLE` / `&mut HASHTABLE` (the globals as a value).
* Generic `T` / `void *` payloads -> `usize` tokens (the wrapper carries `void *` as `uintptr_t`; the harness cannot
  generate `void **` inputs). `hash_table: Vec<Option<T>>` -> `Option<Vec<usize>>`: `None` = the NULL table (before
  the first `dht_init_table`), slot value 0 = `None`. (`If(.., VecView, EmptyVec)` was the first choice; `EmptyVec`
  inside `If` has no C type on CBMC, below.)
* Bounds: C `unsigned` -> RBench's `lower_bound: i32, higher_bound: i32` fields as bit-preserving casts; the getters
  keep `u32`.
* `dht_read -> &Option<T>` -> `Option<usize>` (the stored token). `dht_write(data: T)`: a present payload, so
  `requires data != 0`.
* `requires`: the state invariant (NULL table <=> bounds 0/0; else `upper > lower` and `upper - lower` valid slots)
  and the C's `assert`s (`dht_is_initialised()` for getters / read / write, `lower <= location < upper`,
  `new_upper_bound > new_lower_bound`); for `dht_init_table` additionally `new_upper - new_lower <= 3` (bound for
  CBMC).

### Reference contracts
All 8 pass: `dht_init` **certified**, the other 7 validated (bounded by N; `Frame(*st)` obligations for the
read-only functions hold). 32 obligations valid, 0 counterexamples (`crust_status`, 863 s with faults).
Under `"cbmc": {"malloc_may_fail": true}` (a copy of the entry, `dht_init_table_st` only) A is **falsified**:
see Findings.

### Faults
| fault | verdict |
|---|---|
| `dht_write`: post-state from the pre-state (`Pre` instead of `Post`) | REJECTED A |
| `dht_read`: location bounds not required (the C's asserts dropped) | REJECTED A (out-of-bounds read of the table) |
| `dht_init_table`: new table viewed with the old size | REJECTED A (beta reads outside the new table) |
| `dht_is_initialised`: polarity inverted | accepted (information-preserving; and B counterexamples are inconclusive with mutable globals anyway) |
3 / 4 rejected.

### Findings
* **C bug (confirmed)**: `dht_init_table` tests `((size_t)new_hash_table) == -1` for a failed `malloc`; `malloc`
  returns NULL, so on failure the initialisation loop writes through NULL. CBMC (malloc may fail):
  "dereference failure: pointer NULL in new_hash_table[i], dht.c:54", e.g. `new_lower = 2147483645, new_upper =
  2147483648`. Native: `dht_init_table(0, 0xFFFFFFFF, false)` under `ulimit -v 1000000` -> segmentation fault
  (`native/dht_mf.c`). Also `new_hash_table_size * sizeof(void *)` is computed in `unsigned int *
  size_t` (no overflow on LP64, but `(upper - lower)` up to 2^32 - 1 slots are attempted).
* **Interface problems**: RBench's `i32` bound fields vs the C's `unsigned` (and RBench's own `u32` getters):
  bounds >= 2^31 become negative in the struct (only a cast here, B passes). `dht_write(data: T)` cannot express
  the C's `dht_write(loc, NULL)` (clearing a slot); `Vec<Option<T>>` can. `dht_read` returns a borrow
  `&Option<T>` where the C returns the stored pointer.
* Payloads are stored, not copied (the C table holds the caller's pointers; Rust's `T` is moved in).

### Remaining blockers / tool gaps
* **B with mutable globals**: B counterexamples are inconclusive whenever the program has mutable globals, even
  when the wrapper overwrites them from its arguments first (every B-type fault would be undecided here).
* `EmptyVec` inside `If(.., VecView(..), EmptyVec)`: "no C representation for the Rust type Vec<_>".
* `bool` C returns / parameters must be written `Return != 0` / `migrate != 0` (a bare `Return` of C `_Bool`
  against Rust `bool` is a type error "Return has type bool, Rust returns bool").
* Unbounded-proof stage: `goto-instrument` fails with "symbol '__CPROVER_malloc_is_new_array' already has an
  initial value" (enforce-contract on harnesses that call `malloc`/`free`), and the unbounded two-copy harness
  failed to preprocess when the header was not listed in `sources` (the proof copies only the listed sources:
  "dht.h: No such file or directory"; listing `c/dht.h` fixes it).
* `void **`, `void *` payloads (carried as integers by the wrapper), `syslog` (modelled), generic `T`.

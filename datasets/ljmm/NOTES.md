# ljmm (CRUST-bench) — nothing in scope

Source: CBench/ljmm (`ljmm.c`, `ljmm.h`, copied to `c/`); prescribed interface: RBench/ljmm/src/interfaces/ljmm.rs
(`rust_interface/`).

## Slice
None (0 of 9 C functions). No `migration.json` / `reference/`.

## Excluded (blocking constructs)
Every function reads or writes the **mutable global** `static ljmm_t ljmm` (page size, bounds, buffer, flags):
| C function | RBench | blocking construct |
|---|---|---|
| `ljmm_init` (constructor) | `fn ljmm_init() -> i32` | mutable global; `sbrk`, `sysconf`, `mmap`; string literal `"/proc/self/maps"`. Also: C returns `void`, the header and RBench say `int` |
| `ljmm_finalize` (destructor) | — | mutable global, `munmap` |
| `ljmm_let_OS_take_care_1G_2G(int)` | `fn ljmm_let_os_take_care_1g_2g(turn_on: i32)` | only effect is a write to the mutable global |
| `ljmm_test_set_test_param(const char*, void*, int)` | `fn ljmm_test_set_test_param(map_file: &str, sbrk0: usize, page_size: i32)` | mutable global; `const char*` stored (string), `void*` -> integer |
| `read_maps_to_buffer` | — (static) | `open`/`read`/`close` (I/O), global buffer |
| `page_align_addr` | — (static) | reads the global page size |
| `parse_addr(const char*, uintptr_t*)` | — (static) | NUL/delimiter-terminated string scan with no length; no RBench counterpart |
| `find_best_fit(size_t)` | — (static) | I/O via `read_maps_to_buffer`, globals |
| `__wrap_mmap64(...)` | — | `mmap`, globals |

The only global-free function, `parse_addr`, is static and has no prescribed Rust signature; it also scans an
unbounded character string (no length parameter), outside the subset.

## Findings
* **Interface mismatch**: `ljmm_init` is `static void` in `ljmm.c` but `int ljmm_init(void)` in `ljmm.h`, and RBench
  follows the header (`-> i32`): there is no C return value to map.
* RBench turns the hidden global state into free functions with no state parameter, so a contract would need a
  model of global state (`ljmm_t` as an implicit `&mut` context) — not expressible today.
* Tool gaps: mutable globals (all 9 functions but `parse_addr`), system calls / I/O, strings.

## CBMC back end (wave 3)

### Slice / functions
`migration.json` sources: the unchanged `c/ljmm.c` plus `wrap/ljmm_state.c` (included after it in the same
translation unit, so the `static ljmm_t ljmm` global and the static functions are visible). Each wrapper installs an
explicit state `ljmm_t *st` as the global, calls the real C function, and copies the global back:
`ljmm_let_OS_take_care_1G_2G_st(st, turn_on)`, `ljmm_test_set_test_param_st(st, map_file, sbrk0, page_size)`.
The wrapper file also gives bodies to `sbrk` / `__real_mmap64` (environment models): CBMC runs the
`__attribute__((constructor)) ljmm_init` before `main`, and without bodies every harness was "undecided" (the
constructor's result is overwritten by every wrapper, so the models do not affect the checked behaviour).
`"backend": "cbmc"`, `N = 3`. Checked: 2 of the 9 C functions (the 2 non-constructor RBench functions).

### Prescribed interface normalisations
* RBench's state-less free functions -> an explicit `state: &mut Ljmm` first parameter (the hidden global made a
  value; the only way the effect of these `void` functions is observable at all).
* `Ljmm { page_size, page_mask, addr_upbound, addr_lowbound: usize, map_file: Option<String>, buf_len: i32,
  os_take_care_1g_2g: bool, init_succ: bool }`: `char` flags -> `bool` (the C only tests them for zero);
  `map_file` (`NULL` after `ljmm_finalize`) -> `Option<String>`; `dummy_blk` / `buffer` (mmap'd internals) not mapped.
* `void *sbrk0` -> `usize` (RBench) — the wrapper takes a `uintptr_t` and casts.
* `page_size`: `requires` a positive power of two (the C's `ASSERT`, compiled out without `DEBUG`).
* Not checked: `ljmm_init` (RBench `-> i32`; C `static void` constructor doing `sbrk`/`sysconf`/`mmap`), the static
  helpers without RBench counterparts (`read_maps_to_buffer`, `find_best_fit`: `open`/`read` of `/proc/self/maps`;
  `page_align_addr`, `parse_addr`), `__wrap_mmap64`, `ljmm_finalize`.

### Reference contracts
| function | status | notes |
|---|---|---|
| `ljmm_test_set_test_param_st` | validated | A (incl. `page_mask == page_size - 1`, `Frame(CStr(map_file))`), B pass |
| `ljmm_let_OS_take_care_1G_2G_st` | **falsified** (A obligation) | real C problem, below |
7 obligations: 6 valid, 1 counterexample (49 s with faults).

### Faults
| fault | verdict |
|---|---|
| set_test_param: post-state taken from the pre-state (`Pre` instead of `Post`) | REJECTED A |
| set_test_param: `page_size` dropped from the Rust call (`alpha.page_size = 4096`) | accepted — **undecided B**: CBMC finds the two runs, but the program has a mutable global, so B counterexamples are inconclusive by rule (tool gap below) |
| set_test_param: `map_file` not required to be a valid string | REJECTED A |
| let_OS: `turn_on` narrowed (`turn_on as i8 as i32`) | accepted — same B rule |
2 / 4 rejected; both accepted faults are B refutations that CBMC finds and the mutable-globals rule discards.

### Findings
* **C problem (truncation)**: `ljmm_let_OS_take_care_1G_2G(int turn_on)` stores `turn_on` into the `char` field
  `OS_take_care_1G_2G`; `turn_on = 256` (non-zero, "on" per RBench's doc and the usual C convention) stores 0
  and turns the feature *off*. CBMC counterexample `turn_on = 256`; confirmed natively (gcc + ASan/UBSan, no
  sanitizer report, the value is silently truncated): `turn_on=256 -> OS_take_care=0`
  (`native/ljmm_trunc.c`). A Rust port with `turn_on != 0` differs from the C here.
* **Interface problem**: the RBench functions take no state and return nothing; the C's only effect is on the hidden
  global, so a contract for the prescribed signatures has `beta = ()` and is vacuous (any implementation, including
  a no-op, satisfies it). The state-passing normalisation is needed for any check to mean something.
* `ljmm_test_set_test_param` stores the caller's `map_file` pointer (aliasing: later changes to the caller's buffer
  change the file read); a Rust `&str` argument would have to be copied into an owned `String`.
* Earlier: `ljmm_init` is `static void` in C but `int ljmm_init(void)` in the header and RBench (`-> i32`).

### Remaining blockers / tool gaps
* **B with mutable globals**: every B counterexample is inconclusive when the program has a mutable global, even
  when the checked function (here a wrapper) overwrites the whole global from its arguments first.
* Constructors: CBMC runs `__attribute__((constructor))` functions before the harness `main`; their system calls
  need models.
* System calls / I/O (`sbrk`, `sysconf`, `mmap`, `open`/`read`), pointer -> integer casts in terms.

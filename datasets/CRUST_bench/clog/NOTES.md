# clog (CRUST-bench) — single-header logging library (nothing in scope)

Source: CBench/clog/src/clog.h (18 functions under `CLOG_MAIN`); prescribed interface:
RBench/clog/src/interfaces/clog.rs. No slice, no contracts.

## Blocking constructs
Every public function indexes the **mutable global** `struct clog *_clog_loggers[CLOG_MAX_LOGGERS]`
(an array of pointers to heap structs) by the logger id; the checker rejects mutable globals on use.

| function(s) | further blockers |
|---|---|
| `clog_init_path`, `clog_init_fd` | `open`/`close`, `errno`/`strerror`, `malloc`, `strcpy` of string literals into `char fmt[256]` fields; Rust `&str`, `File`, `io::Result<()>` |
| `clog_free` | `close`, `free`, writes NULL into the global array |
| `clog_set_level` | global array; `enum clog_level` → Rust `enum ClogLevel`; `-> Result<(), ()>` |
| `clog_set_fmt`, `clog_set_date_fmt`, `clog_set_time_fmt` | `strlen`, `strcpy` (strings) |
| `clog_debug/info/warn/error`, `_clog_log`, `_clog_err` | variadic (`...`, `va_list`, `vsnprintf`), `write`, `time`/`localtime` |
| `_clog_append_str/int/time`, `_clog_format`, `_clog_basename` | `char **dst` (pointer to pointer), `realloc`, `strcat`, `strftime`, `strrchr` |

The only integer-only logic is `clog_set_level`'s `(unsigned) level > CLOG_ERROR` check, and it is
reached only through the global array.

## Findings (by reading)
* No bounds check on `id`: every API function indexes `_clog_loggers[id]` with a caller-supplied
  `int id` (negative or `>= CLOG_MAX_LOGGERS` is an out-of-bounds access); RBench makes `id` a
  `usize` (negative ids impossible, the upper bound still unchecked by the signature).
* `_clog_append_str` doubles `new_size` until it fits; with `cur_size == 0` it loops forever
  (not reachable from `_clog_format`, which passes 4096).
* RBench `Clog.fmt: [char; 256]` replaces the C byte array with 256 Unicode scalars.
* Tool gaps: mutable globals, strings, variadic functions, I/O, pointers to pointers, Rust enums.

## CBMC back end (wave 3)

### Slice / functions
No slice. `migration.json` lists `c/clog_main.h` (wave-3 addition: two `#define`s, `CLOG_MAIN` to compile the
single header's definitions and the library's own `CLOG_SILENT` option, so `_clog_err` does not print to
`stderr`) and the real `c/clog.h`. `"backend": "cbmc"`, `N = 3`, `"cbmc": {"unwind": 32}` (the `strcpy`
of the 23-byte default format in `clog_init_fd` needs it; at the default unwind 6 no execution completed).
Selected (5 / 18 C functions): `clog_init_fd`, `clog_free`, `clog_set_level`, `clog_set_date_fmt`,
`clog_set_fmt`, all entry points observing `ret`. Not selected: `clog_init_path` (`open`, a path),
`clog_set_time_fmt` (**no RBench counterpart**), `clog_debug/info/warn/error`, `_clog_err`, `_clog_log`
(variadic, `write`, `time`), `_clog_append_*`, `_clog_format`, `_clog_basename` (internal; `char **`,
`realloc`, `strftime`).

### Prescribed interface normalisations
* `int id` → `id: usize` with `requires 0 <= id < 16` (`CLOG_MAX_LOGGERS`; the C does not check it).
* `enum clog_level level` → `ClogLevel` (`enum ClogLevel { Debug, Info, Warn, Error }`, W1-dsl fieldless
  enum) by `EnumOf(ClogLevel, level)`, requires `0 <= level <= 3` (the C rejects larger values with 1;
  a Rust `ClogLevel` cannot hold them).
* `const char *fmt` → `fmt: &str` = `CStr(fmt)`.
* `int` status → `Result<(), ()>` = `ResultIf(Return == 0, (), ())`.
* `clog_init_fd(id, file: File) -> io::Result<()>` → **`fn clog_init_fd(id: usize, file: i32) -> Result<(), ()>`**:
  `File` is normalised to its raw descriptor and `io::Error` to `()` (neither type is expressible; the C
  reports no error detail either).

### Reference contracts (statuses)
25 obligations: 24 valid, 1 unsupported (inconclusive), 0 counterexamples (61 s with faults).
| function | status | note |
|---|---|---|
| `clog_free` | certified | |
| `clog_set_level` | certified | |
| `clog_set_date_fmt` | validated | `CStr` bounded by N, no unbounded proof (`CStr` has no loop-free encoding) |
| `clog_set_fmt` | validated | same |
| `clog_init_fd` | inconclusive | B: CBMC finds two runs with equal α and different results (the second run sees the logger the first created, "already initialized" → 1), discarded because the program has mutable globals. The A proof attempt also failed with a goto-instrument error (`symbol '__CPROVER_malloc_is_new_array' already has an initial value`): a W2-proof tool bug on a function that calls `malloc` |

**Caveat (important):** every harness starts from the globals' initializers (`_clog_loggers` all NULL), so
the set_* functions are only explored on the "no such logger" path (return 1); "certified" here means
"for every argument, from the initial registry", not for every reachable registry state. The registry is
hidden module state on both sides (Rust keeps its loggers in a global too), and the contract language has
no way to relate C globals to Rust state.

### Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| `clog_set_level` levels 1-based (`EnumOf(ClogLevel, level + 1)`) | REJECTED A (not a discriminant at level 3) |
| `clog_set_level` id bound dropped (`requires id >= 0`) | REJECTED A: out-of-bounds read `_clog_loggers[id]` (clog.h:349), confirmed natively (ASan global-buffer-overflow, UBSan index 16 out of bounds) |
| `clog_set_fmt` status polarity inverted | accepted (information preserving; and only the "no logger" path is explored) |

2/3 rejected.

### Findings
* C: no bounds check of `id` in any API function — confirmed by CBMC + ASan for `clog_set_level(16, ..)`;
  the RBench `usize` excludes negative ids but not `id >= 16`.
* Interface: RBench has no `clog_set_time_fmt` (the C API function is dropped).
* cfront marks `const char *const CLOG_LEVEL_NAMES[]` as a mutable global (harmless here).

### Remaining blockers
* Mutable global state: no nondeterministic initial globals in harnesses, two-run refutations
  inconclusive; contracts cannot mention globals.
* `File` / `io::Result`, `open`/`write`/`time` I/O, variadic functions, `std::fmt::Arguments`.

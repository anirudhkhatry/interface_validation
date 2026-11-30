# avalanche (CRUST-bench) — hash avalanche test (nothing in scope)

Source: CBench/avalanche/src/avalanche.{c,h} (4 functions; tests/ not counted); prescribed interface:
RBench/avalanche/src/interfaces/avalanche.rs.

## Slice
None. `c/` and `rust_interface/` hold the sources; there is no `migration.json`.

## Excluded (all 4 functions)
| function | blocking constructs |
|---|---|
| `avalanche(hash_f, FILE*, uint64_t, matrix_t*)` | `FILE *` + `fread` (I/O), `double` matrix entries (`MATRIX_SET(.., curr + 1)`, `vals[k] /= key_count`), callback writing through a `uint32_t *` out-buffer, `char *key` byte buffer; Rust takes `&mut dyn Read` and a `fn(&[u8], &mut [u32])` |
| `matrix_alloc(n_rows, n_cols)` | `matrix_t` has a `double *vals` field (`calloc(sizeof(double), ..)`); Rust `Matrix { vals: Vec<f64> }` |
| `matrix_free(matrix_t*)` | same struct; Rust has no counterpart (Drop) |
| `matrix_fprintf(FILE*, const char*, const matrix_t*)` | I/O, format string, doubles |

Front end: `parse_c` skips every function (`type double (line 18)`: the `matrix_t` declaration).
The RBench `matrix_get` / `matrix_set` methods correspond to C macros (`MATRIX_GET/SET`), not functions.

## Findings
* Tool gaps: floating point (struct field `double *`, double arithmetic) — 4/4 functions; `FILE *` I/O.
* Interface: `avalanche` takes a plain `fn` pointer (`HashFn`), so a Rust hash cannot capture state,
  where the C `hash_f` likewise has no context argument — consistent.

## CBMC back end (wave 3)

### Slice / functions
No slice: `migration.json` lists the real `c/avalanche.h`, `c/avalanche.c` and a two-function file
`c/matrix_access.c` (wave-3 addition) that turns the `MATRIX_GET` / `MATRIX_SET` macros of `avalanche.h`
into functions `matrix_get` / `matrix_set` (the bodies are the macros, unchanged), because the RBench
methods `Matrix::matrix_get` / `matrix_set` correspond to those macros. `"backend": "cbmc"`, `N = 3`,
`"functions": ["matrix_alloc", "matrix_get", "matrix_set"]`; entry points `matrix_get` (ret),
`matrix_set` (M). Not selected: `avalanche` (`FILE *` + `fread`, a `hash_f` callback with an out-buffer:
neither `&mut dyn Read` nor a `fn(&[u8], &mut [u32])` parameter is expressible), `matrix_free` (no Rust
counterpart: `Drop`), `matrix_fprintf` (`FILE *`, format string).

### Prescribed interface normalisations
* `Self` → `Matrix`; `&self` / `&mut self` → `M: &Matrix` / `M: &mut Matrix` (the C parameter name).
* `matrix_t *` returned by `matrix_alloc` → `Matrix` by value (`Post(Matrix { .. Return.f .. })`).
* `Matrix.vals: Vec<f64>` = `VecView(M.vals, M.n_rows * M.n_cols)`.
* Domain: `n_rows * n_cols` does not overflow (`M.n_cols == 0 || M.n_rows <= u64::MAX / M.n_cols`),
  `row < n_rows`, `col < n_cols` (the macros do not check; Rust indexing would panic);
  `matrix_alloc`: `n_rows, n_cols <= 3` (the C does not check the `calloc` size product either).

### Reference contracts (statuses)
**Not checkable: all 3 functions are blocked before any CBMC run.** `load_project` builds the program
model with cfront even on the CBMC back end, and cfront rejects the `double` type: the typedef
`matrix_t { ...; double *vals; }` makes every function of the file unsupported
(`type double (line 16)`), so `apply_proposal` reports `unknown function matrix_alloc / matrix_get /
matrix_set` and no obligation is generated (crust_status: `{}` verdicts, no statuses). The contracts in
`reference/contracts.json` are written for the prescribed interface and use only W1-dsl `f64` terms; they
are ready to run once cfront (or the CBMC back end's program model) admits floating-point types.

### Faults (`reference/faults.json`, 3)
`matrix_get` row/col swapped; `matrix_set` post-state from `Pre`; `matrix_alloc` `vals` of `n_rows`
elements. crust_status reports them "rejected" only because their parse step fails the same way
(`unknown function`): **not a meaningful verdict** (0 decided).

### Findings
* C (by inspection, not checked): `matrix_alloc` does not check `malloc` / `calloc` results nor the
  `n_rows * n_cols` overflow; `avalanche` divides by `key_count` only when it is non-zero (fine) and
  computes `char i_mask = 0x80 >> i_bit`, an implementation-defined conversion of 128 to `char` for
  `i_bit = 0` (the XOR still flips the right bit on two's-complement targets).
* Interface: consistent (as before).

### Remaining blockers
* **Floating point in the program model** (cfront `type double`): all 3 selectable functions.
* `FILE *` I/O and function-pointer parameters (`avalanche`, `matrix_fprintf`).

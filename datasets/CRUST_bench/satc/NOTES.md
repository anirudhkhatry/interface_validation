# satc (CRUST-bench) — separating-axis collision tests, header-only (out of scope: floating point)

Source: `CBench/satc/satc.h` (header-only library, copied to `c/`); prescribed interface:
`RBench/satc/src/interfaces/satc.rs` (copied to `rust_interface/`). ~45 C functions.

**Nothing in scope; no slice.** Every function operates on `double` points (`double *p` with `p[0]`, `p[1]`),
returns heap-allocated `double*` (`satc_point_create`, ...), uses `sqrt`/`cos`/`sin`, or takes `double **points`
(pointer to pointer) inside polygon structs. The only integer-returning functions are
`satc_voronoi_region(double*, double*) -> int` and the `bool` collision tests, all computed from doubles.

Prescribed interface: points as `[f64; 2]`, polygons with `Vec<[f64; 2]>` — floats are outside the DSL.

## Findings
* Tool gap: floating point (all functions); pointers to pointers (`double **points`, 6 functions).
* Interface (by reading): C functions such as `satc_point_add(p, q)` mutate `p` in place and return it; RBench
  returns a fresh `[f64; 2]` from `&[f64; 2]` inputs. A C caller relying on the in-place update (e.g. chained
  `satc_point_sub(satc_point_copy(t, a), b)`) needs the Rust caller to assign the result — the D-cut check
  would flag the dropped write if floats were supported.

## CBMC back end (wave 3)

**Still nothing checkable: floating point in signatures.** The CBMC back end takes every function's
declaration from the checker's front end (cfront, `load_project`), which has no `double` type: all 30
functions with a `double` parameter / result are skipped ("type double (line ..)"), and the structs
(`satc_circle_t`, `satc_box_t`, `satc_response_t`, `satc_polygon_t`, all with `double` fields) are
opaque to the contract type checker ("field access on a non-struct: Return.overlap" on
`satc_response_create`). No `reference/` therefore (no faults either).

**Prepared for when floats reach the declarations** (`attempt_cbmc/`, not part of the dataset runs):
* `contracts_f64.json` + `migration_f64.json`: 16 functions with RBench counterparts (`satc_point_copy /
  perp / reverse / add / sub / scale_xy / scale_x / create / rotate / normalize / project / reflect`,
  `satc_voronoi_region`, `satc_point_in_circle`, `satc_circle_create`, `satc_box_create`,
  `satc_response_create`) with normalisations: `[f64; 2]` → `struct Point { x: f64, y: f64 }` (no
  fixed-size array type in the DSL; `Slice` is integer-only), `*p`, `*Offset(p, 1)` for `p[0]`, `p[1]`;
  structs without the C `type` tag and without the `void *a, *b` back-pointers of the response;
  `requires` finite inputs (`x - x == 0.0`), because B compares results with IEEE `==` and a NaN result
  makes two runs on *identical* inputs differ.
* A bit-pattern experiment (`migration.json`, `reference/contracts.json`, `wrap/satc_bits.c`:
  `satc_point_add` on `uint64_t[2]` reinterpreted as `double[2]`, `struct PointBits { x: u64, y: u64 }`):
  A validated (bounded), B **timed out** (120 s, two copies of two `double` additions in CBMC's
  bit-blasted floating point), the unbounded proof failed with a goto-instrument error ("symbol
  '__CPROVER_malloc_is_new_array' already has an initial value"). Also: the C writes `p` in place while
  the prescribed `p: &[f64; 2]` is immutable — check A did *not* flag the write to a shared-borrow
  parameter (only D-cut would, inside a caller).

**Findings.**
* **C bug (confirmed natively):** `satc_point_rotate` computes `y' = x·sin(a) − y·cos(a)` instead of
  `x·sin(a) + y·cos(a)`: `satc_point_rotate((0, 1), 0)` gives `(0, −1)` (gcc, printed). Rotation by 0
  mirrors the point; used by `satc_polygon_set_angle` → `_satc_polygon_recalc`. Not detectable by
  interface checks (a correct-by-intent Rust port would differ: behavioural, not representational).
* In-place mutation vs. RBench's value-returning signatures (unchanged from before).

**Remaining blockers.** `double` in signatures / struct fields (all functions); `double **` polygon
point arrays (6 functions; no nested sequences in the DSL); `alloca`, `sqrt`/`sin`/`cos` (CBMC has
models; not reached); CBMC float cost for two-copy B harnesses.

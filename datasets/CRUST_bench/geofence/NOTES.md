# geofence (CRUST-bench) — point-in-polygon on lat/lon (out of scope: floating point)

Source: `CBench/geofence/src/geofence.{c,h}` (copied to `c/`); prescribed interface:
`RBench/geofence/src/interfaces/geofence.rs` (copied to `rust_interface/`). 4 C functions.

**Nothing in scope; no slice.** Every function computes on `double` (`point { double x, y; }`), and the
conversions call `log`, `tan` (libm):

| C function | blocking constructs |
|---|---|
| `lat2y_m(double)` | double, `log`, `tan`, `M_PI` |
| `lon2x_m(double)` | double |
| `is_point_in_polygon(point*, const point*, size_t)` | struct of doubles, double comparisons/division |
| `is_position_in_geofence(point*, const point*, size_t)` | VLA of structs (`point xy[n]`), double, malloc of a struct of doubles |

Prescribed interface: `Point { x: f64, y: f64 }`, `&[Point]` for (pointer, count) — a natural mapping, but floats
are outside the DSL and the C subset.

## Findings (by reading, not checked)
* C bug: `is_position_in_geofence` leaks `p_m` (malloc'd, never freed) on every call.
* `number_of_vertices == 0` declares a zero-length VLA (`point xy[0]`), undefined behaviour in C; it then returns
  false through `is_point_in_polygon`.
* Tool gap: floating point (4/4 functions).

## CBMC back end (wave 3)

### Slice / functions
`migration.json` lists the real `c/geofence.h` + `c/geofence.c` (no slice), `"backend": "cbmc"`,
`N = 3`, functions `lat2y_m`, `lon2x_m`, `is_point_in_polygon`, `is_position_in_geofence`
(4 / 4), all with prescribed signatures as `fixed_interfaces`. CBMC compiles a harness for all 4
(`eval/cbmc_diff_parse.md`).

**Nothing runs**: the CBMC back end takes its function table from the old front end
(`load_project` → `cfront.parse_c`), and `parse_c` rejects every function that mentions `double`
(`type double (line 28)` …), so all 4 are in `CProgram.unsupported` and `apply_proposal` reports
`unknown function lon2x_m` etc. The W1-dsl float terms (`f64`, float literals, `as f32`) and the
W1-decls `CFloat` type exist, but the integration step from W1-decls declarations to the state's
function list is missing. (Not patched, per the rules.)

### Prescribed interface normalisations
* Private Rust helpers (`deg2rad`) have no C function (C macro `DEG2RAD`); not mapped.
* `(const point *vertices, size_t number_of_vertices)` → `&[Point]` (`Slice(vertices, n)`);
  `point *p_ptr` → `&Point` (`Point { x: p_ptr.x, y: p_ptr.y }`).

### Reference contracts (`reference/contracts.json`, written, not checkable yet)
| function | contract | status |
|---|---|---|
| `lon2x_m` | `alpha.lon = lon`, `beta = Return` | not run (unknown function: `double`) |
| `lat2y_m` | `alpha.lat = lat`, `beta = Return` | not run (same); would also call `log`/`tan` — whether CBMC's library has bodies for them is untested |
| `is_point_in_polygon` | `ValidRegion(p_ptr, 1)`, `ValidRegion(vertices, n)`; `p = Point{..}`, `vertices = Slice(vertices, n)`, `beta = Return`, `Frame(*p_ptr)` | not run; additionally `Slice` over `struct point` elements is a `TranslationGap` in `translate.py` (sequences of integers only) |
| `is_position_in_geofence` | as above, plus `n >= 1` (zero-length VLA excluded) | same two gaps |

### Faults (`reference/faults.json`, 4)
f32 narrowing of the `lon2x_m` result / argument, sign flip of `lat2y_m`, last polygon vertex
dropped. `eval/crust_status.py` prints "faults 4/4 rejected" **by `parse` only**: the fault sets
inherit the reference's `unknown function` problems, and the script counts any parse problem as a
rejection. **Genuinely rejected: 0 / 4 (not run).**

### Findings (confirmed natively, `native/leak.c`, gcc + ASan/UBSan)
* `is_position_in_geofence` leaks the `malloc`'d projected point on every call (LeakSanitizer:
  16 bytes per call).
* `number_of_vertices == 0` declares a zero-length VLA (UBSan: `geofence.c:21: variable length
  array bound evaluates to non-positive value 0`); the call then returns false.
* Interface: the Rust `&[Point]` carries its length, the C trusts `number_of_vertices`; the
  mapping is the natural one, but it can only be checked once struct-element slices are supported.

### Remaining blockers
`double` in cfront's function table (4 / 4 functions); `Slice` of struct elements (2 / 4).

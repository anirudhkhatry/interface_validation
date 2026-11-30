# 2DPartInt (CRUST-bench) — nothing in scope (floating point)

Source: `c/collisions.c` (5 functions), `c/functions.c` (10 functions); prescribed interface:
`rust_interface/*.rs`.

## Slice
None.

## Excluded (blocking constructs)
* Every function computes with `double`: `find_col`, `find_row`, `find_square` (double
  coordinates, `floor`, `fabs`), `compute_contacts` (overlaps of particles, `sqrt`), all of
  `functions.c` (forces, velocities, displacements). Floating point is outside the modelled
  subset (`CUnsupported: floating-point`), and the Rust interfaces use `f64`, which the DSL
  has no type for.
* `fill_grid` / `compute_contacts` additionally use pointers to pointers (`Particle **grid`,
  `Particle const *const *const grid`) and an intrusive linked list (`Particle *next`);
  the Rust interface represents the grid as `&Vec<&mut Vec<&data::Particle>>`.
* `size_triangular_matrix` is declared in `functions.h` and in the Rust interface but has **no
  C definition** (nothing to check).
* `csv.h`, `debug.h`, `config.h`, `initialization.h`: file I/O / C++ streams, no C definitions
  in `src/`.

## Findings
* Interface remark (not checked): RBench `Particle.next: Option<Box<Particle>>` turns the C
  intrusive list over the `particles` array (nodes owned by the array) into owned boxes; and
  RBench `collide_two_particles` takes `previous_normal: f64, previous_tangent: f64` by value
  and `forces_p2: &Vector` (immutable), while the C writes `*previous_normal`,
  `*previous_tangent` and `force_p2->x_component` — the prescribed Rust signature cannot return
  those effects (and it adds a `properties_p1` parameter the C does not have). This would be a
  check-A/D finding if floating point were modelled.
* Tool gap: floating point (all 15 functions).

## CBMC back end (wave 3)

### Slice / functions
`migration.json`: sources `c/data.h`, `c/functions.h`, `c/collisions.h`, `slice/functions.c`,
`c/collisions.c`; `"backend": "cbmc"`, `N = 2`; `"functions": find_col, find_row, find_square`.
`slice/functions.c` = `c/functions.c` with the GCC double-suffix `9.81d` written `9.81` (pycparser rejects
the suffix; same value). Headers are listed because the loader drops `#include` lines.

**Nothing runs.** The project loader (`load_project` → cfront `parse_c`) still decides which C functions
exist, and cfront has no `double` type: all 15 functions are `unsupported: type double (line ...)`
(their signatures, or the structs `Particle` / `Vector` / `ParticleProperties` / `Contact` they use), so
`p.functions` is empty and the contracts are reported as "unknown function". The CBMC back end itself
(W1-decls `CFloat`, W1-dsl `f64`) never sees them.

### Prescribed interface normalisations
None needed for the three scalar functions (`f64`, `i32` one to one).

### Reference contracts (`reference/contracts.json`; parse, not run)
`find_col`, `find_row`, `find_square`: identity on the scalars, `beta_ret = Return`. `requires` keep
`floor(...)` inside `int` (in C an out-of-range `double → int` conversion is undefined, Rust `as` saturates)
and exclude NaN: coordinates in `[-1e6, 1e6]`, `square_length` in `[1e-3, 1e3]`, `1 <= x_squares, y_squares <= 1000`.
Statuses: none (0 functions loaded).

### Faults (`reference/faults.json`)
`find_col` 1-based column, `find_square` x/y swapped, `find_row` `square_length` narrowed to `f32`: all
reported "rejected by parse" by `eval/crust_status.py`, which is spurious — the reference itself has the same
"unknown function" problems (the script does not subtract the reference's problems). Real verdict: undecided.

### Findings
None new; the interface remarks above (`collide_two_particles` drops the C's writes through
`previous_normal` / `previous_tangent` / `force_p2`; `Particle.next` as an owned `Option<Box<Particle>>`) stand.

### Remaining blockers
* Project loader: cfront rejects `double` → no float function reaches the CBMC back end (all 15).
* Recursive Rust types (`Particle.next: Option<Box<Particle>>`) cannot be declared in `types`
  (`compute_distance`, `compute_overlap`, `displace_particle`, `fix_displacement`, `compute_forces`,
  `compute_contacts`, `fill_grid`).
* Pointers to pointers (`Particle **grid`) and Rust `&Vec<&mut Vec<&Particle>>` (`fill_grid`, `compute_contacts`).
* Arrays of structs as Rust slices without a C length (`compute_velocity`, `compute_displacement`,
  `compute_acceleration`: the C indexes `particle_index` into an unbounded array).

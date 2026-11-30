# leftpad (CRUST-bench) — nothing in scope (strings)

Source: `c/leftpad.c` (1 function); prescribed interface: `rust_interface/leftpad.rs`
`pub fn leftpad(str: &str, padding: &str, min_len: usize, dest: &mut [u8]) -> usize`.

## Slice
None. The project has a single function and it is outside the modelled subset.

## Excluded (blocking constructs)
* `leftpad` scans NUL-terminated strings (`while (str && str[str_len]) str_len++`, `!padding[0]`),
  substitutes the **string literal** `" "` for an empty padding (`CUnsupported: string literal`),
  and writes a NUL terminator into `dest`.
* The prescribed interface takes `&str` for `str` and `padding`: `&str` is out of scope for the
  contract language (no string type, no relation between a NUL-terminated C buffer and a Rust
  string slice). `dest: &mut [u8]` also drops the C `dest_sz` parameter (its length is
  `dest.len()`), which would be expressible, but only together with the strings.
* `bin/main.c` and `tests.c`: I/O / test drivers.

## Findings
* Interface remark (not checked): the C contract "dest NULL or dest_sz 0 → only compute the
  length" maps to an empty `dest` slice in Rust; `NULL` `str`/`padding` (allowed by the C) have no
  `&str` counterpart, so the Rust interface narrows the domain.
* Tool gaps: strings / string literals; no `&str` in the DSL.

## CBMC back end (wave 3)

### Slice / functions
No slice: `migration.json` lists the real `c/leftpad.c` (`"backend": "cbmc"`, `"functions": ["leftpad"]`,
`N = 3`); `leftpad` (1/1 C function) is an entry point observing `ret` and `dest`.

### Prescribed interface normalisations
* `dest: &mut [u8]` → **`dest: &mut [i8]`**. The C buffer is `char *` (signed `i8` in the DSL);
  `SliceMut(dest, dest_sz)` has type `&mut [i8]`, and check A requires a `&mut [T]` parameter to be built
  by a bare `SliceMut` (`dsl._check_mutability`), so the reinterpreting cast `SliceMut(..) as &mut [u8]`
  is rejected ("&mut [T] must be built with SliceMut"). Same bytes, different signedness label.
* `str`, `padding: &str` = `CStr(str)`, `CStr(padding)` (NUL-terminated, the NUL not included).
* `dest_sz` is dropped (it is `dest.len()`): `dest = SliceMut(dest, dest_sz)`.
* Domain: `str`, `padding`, `dest` non-NULL (`Len(CStr(..)) >= 0` makes the strings readable;
  `ValidRegion(dest, dest_sz)`). The C also accepts NULL `str` (empty), NULL `padding` (" ") and NULL `dest`
  (length only): these have no `&str` / `&mut [u8]` counterpart (the Rust interface narrows the domain;
  an empty padding still selects `" "` and `dest_sz = 0` is the empty slice).

### Reference contracts
`leftpad`: **validated** (A: types, non-vacuity, UB / obligations `Frame(CStr(str))`, `Frame(CStr(padding))`;
B; D-entry over `ret` and `dest`): 5 valid, 0 counterexamples, 10 s. Bounded only: strings and `dest` are
blocks of ≤ 3 bytes; no unbounded proof ("CStr has no loop-free encoding (CBMC proofs)").

### Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| padding mapped from `str` (copy-paste) | REJECTED B |
| returned length = `Len(CStr(str))` (padding forgotten) | REJECTED D |
| written `dest` read from the pre-state | REJECTED A (structural: β of a `&mut` must read `Post`) |
| `min_len` narrowed to `u32` | REJECTED A (structural: differs from the prescribed signature) |
| `dest` one byte short (`SliceMut(dest, dest_sz - 1)`) | accepted — information preserving: the only byte outside the view is the NUL terminator at `dest[ret]`, which the result determines |

4/5 rejected.

### Findings
* No C bug within the bound (no out-of-bounds read of `padding` wrap-around, no write past `dest_sz`).
* Interface: the Rust `&str` / `&mut [u8]` signature cannot express the C's NULL cases (narrower domain).

### Remaining blockers
* `&mut [u8]` over a `char *` buffer (sign reinterpretation of a mutable slice) — tool gap, normalised.
* Unbounded proof: `CStr` has no loop-free encoding in W2-proof.

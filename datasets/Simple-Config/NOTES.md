# Simple-Config (CRUST-bench) — `.cfg` key/value parser — NO in-scope slice

Source: `CBench/Simple-Config/config.c` (743 lines, 43 functions: scanner helpers,
parse functions, 13 getters, printers), `config.h`. Prescribed interface:
`RBench/Simple_Config/src/interfaces/simple_config.rs`. Files copied to `c/`, `rust_interface/`.
No `migration.json` / contracts.

## Why nothing is in scope
* Data model: `CfgEntry { CfgValType type; char key[33]; CfgVal val; }` with
  `union CfgVal { char string[65]; bool boolean; int integer; float floating; CfgColor color; }`,
  `Cfg { CfgEntry *entries; int count; int capacity; }` grown with `realloc`. The front end has
  no unions and no floats; the Rust side is `enum CfgVal { String(String), ..., Float(f32), ... }`,
  `Vec<CfgEntry>`, `String` keys — none in the DSL.
* Getters (`cfg_get_int`, `cfg_get_int_min/max/range`, `cfg_get_bool`, `cfg_get_color`, ...):
  look the key up with `strcmp` through `get_val`, which returns a `void *` into the union
  (type punning `*(int *)`); `float` getters. Rust takes `key: &str`.
* Parser (`cfg_parse`, `parse_*`, `consume_*`): `const char *` source, `isspace`/`isalpha`,
  `strncmp`, `strtol`/`strtof`, variadic `error(..., fmt, ...)` with `vsnprintf`.
* `Scanner` helpers (`is_at_end`, `peek`, `advance`, ...): in the subset on the C side
  (`Scanner` holds one `const char *`), but the Rust interface declares `struct Scanner` without any
  functions — no counterpart to map to.
* `cfg_parse_file`, `cfg_fprint*`: `FILE *` I/O.

## Findings (by inspection, not checked)
* **Interface problem:** `fn cfg_get_string<'a>(cfg: &Cfg, key: &str, fallback: &'a str) -> &'a str`
  ties the result's lifetime to `fallback` only, so a Rust implementation cannot return the
  string stored in `cfg` (as the C does, `&entries[i].val`) without copying or leaking — the
  signature needs `cfg: &'a Cfg` too.
* `cfg_parse` in C fills a caller-provided `Cfg` and error buffer and returns `0` / `-1`; Rust
  returns `Result<Cfg, CfgError>`; `Cfg.count: i32` and `capacity: usize` duplicate the `Vec`'s
  own length / capacity.
* Tool gaps: unions, floats, strings / `strcmp`, `realloc`, variadic functions (the 28 non-scanner functions); the 15 scanner helpers lack Rust counterparts.

## CBMC back end (wave 3)

**Slice / functions.** None checked: 0 of 49 C functions. No
`migration.json` / `reference/` was added.

**Why, with the CBMC back end.** 14 of the 15 RBench functions (`cfg_parse`, `cfg_parse_file`, the 11 `cfg_get_*`,
`cfg_fprint`) take or build a `Cfg` / `CfgEntry`, whose `union CfgVal` (and `float` field) the
*program model* still rejects: the CBMC back end decides the C side with CBMC, but the list of functions, their
signatures and the contract type checker still come from `cfront.parse_c`, which marks the 26 functions over
`Cfg` / `CfgVal` / `float` as unsupported (`type Union (line 42)`, `type float (line 347)`, `variadic function`
for `error`). Probed on a scratch copy (`/tmp`, not kept) with a projected `struct Cfg { count: i32 }` and
`"functions": ["cfg_get_int", "is_key"]`: the proposal is refused with **`unknown function cfg_get_int`**, while
the scanner helper `is_key` is checked and certified in 2 s. W1-decls (`semadapt/cbmc/decls.py`) reads these
declarations (CBMC_diff: 49/49 harnesses compile), but it is not used by `load_project` / `checks.Context`.
Even with the declarations, the Rust side needs `enum CfgVal { String(String), Bool(bool), Int(i32), Float(f32),
Color(CfgColor) }` — an enum with payloads, still not expressible (W1-dsl has fieldless enums only) — and
`Vec<CfgEntry>` of structs with `String` keys, and `cfg_parse` returns `Result<Cfg, CfgError>` (payload error).
The 23 functions the program model accepts (scanner helpers `is_at_end`, `peek`, `advance`, `skip_*`,
`match_literal`, `consume_int`, `is_key`, ..., plus `init_error`, `read_file`, `cfg_fprint_error`) have no usable RBench
counterpart (RBench declares `struct Scanner` without functions; `cfg_fprint_error(file: &mut File, err: &CfgError)`
only writes to a `FILE *`, which no contract observes).

**Prescribed interface normalisations / reference contracts / faults.** None (nothing expressible).

**Findings.** Unchanged from above (by inspection): `cfg_get_string`'s lifetime is tied to `fallback` only;
`Cfg.count` / `capacity` duplicate the `Vec`'s own.

**Remaining blockers.** (1) unions and `float` in the cfront program model (unknown functions on the CBMC back
end), (2) Rust enums with payloads (`CfgVal`, `Result<_, CfgError>`), (3) variadic `error(...)`, `FILE *` output.

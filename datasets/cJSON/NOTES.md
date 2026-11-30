# cJSON (CRUST-bench, cJSON 1.x) — nothing in scope

Source: `c/cJSON.c`, `c/cJSON.h` (~54 functions); prescribed interface `rust_interface/cjson.rs`.
No slice, no contracts.

**Why nothing is in scope**
* The C data structure `struct cJSON { cJSON *next, *prev, *child; int type; char
  *valuestring; int valueint; double valuedouble; char *string; }` has a `double` field and
  `char *` fields: every function taking a `cJSON *` is rejected at parse time
  (`type double`, checked on `cJSON_GetArraySize`).
* RBench replaces it by `enum CJson { Null, Bool(bool), Number(f64), String(String),
  Array(Vec<CJson>), Object(HashMap<String, CJson>) }` — a recursive Rust enum (no DSL
  counterpart), and `parse(&str) -> Result<CJson, CJsonError>` / `print_*() -> String`.
* Parsing / printing: strings, `strlen`, `sprintf`, `strtod`-like number parsing, `pow`,
  function-pointer hooks (`cJSON_malloc`, `cJSON_free` are mutable global function pointers).
* The only integer-only helper, `pow2gt(int)`, is `static` with no RBench counterpart (it is
  also UB for `x = INT_MIN` (`--x`) and for `x > 2^30` (`x + 1` overflows), found by check A
  when probing it).

## Findings
* Interface redesign (C linked tree with `type` tags → Rust enum with `HashMap` objects)
  changes semantics: C objects keep insertion order and allow duplicate keys, and
  `cJSON_GetObjectItem` is case-insensitive (`cJSON_strcasecmp`); a `HashMap<String, _>`
  keeps neither order nor duplicates and is case-sensitive. Not checkable here (out of scope),
  noted by inspection.
* Tool gaps: floating point in a struct, recursive struct pointers, strings, Rust enums /
  `HashMap`.

## CBMC back end (wave 3)

**Slice / functions.** None checked: 0 of 58 C functions. No `migration.json` / `reference/` was added.

**Why, with the CBMC back end.**
* *Program model*: `struct cJSON` has a `double valuedouble` field, so `cfront.parse_c` marks 47 of the 58 functions
  unsupported (every function that mentions `cJSON`, including `cJSON_CreateFloatArray` / `cJSON_CreateDoubleArray`
  with their `float *` / `double *` parameters). The CBMC back end still takes its function list, signatures and contract type checking from
  cfront, so these functions are **unknown functions** to it (the same refusal as in Simple-Config, probed there),
  although W1-decls reads all 58 declarations and CBMC_diff compiles a harness for each.
* *Rust side*: every RBench function works on `enum CJson { Null, Bool(bool), Number(f64), String(String),
  Array(Vec<CJson>), Object(HashMap<String, CJson>) }` — a recursive enum with payloads and a `HashMap`; the
  contract language has fieldless enums only, no recursive types, no maps. `parse` returns
  `Result<CJson, CJsonError>` with a payload error enum.
* The C functions the program model accepts (`cJSON_strcasecmp`, `parse_hex4`, `pow2gt`, `skip`, `cJSON_Minify`,
  `cJSON_strdup`, `ensure`, `update`, `print_string_ptr`, `cJSON_GetErrorPtr`, `cJSON_InitHooks`) have no RBench
  counterpart, except `skip(const char *in) -> const char *` ↔ `Parser::skip_whitespace(&mut self)` with
  `Parser { input: &str, pos: usize }`. Its contract would need `pos` = `Return - in` (a pointer difference), which
  the contract language does not have, and a `&mut Parser` built over `const char *` storage; not written.

**Prescribed interface normalisations / reference contracts / faults.** None (nothing expressible).

**Findings.** By inspection (unchanged): C objects keep insertion order, allow duplicate keys and are looked up
case-insensitively (`cJSON_strcasecmp`); the RBench `HashMap<String, CJson>` does none of this. `skip` treats
every byte `<= 32` (all control characters) as whitespace, which a Rust `char::is_whitespace` port would not.

**Remaining blockers.** (1) `double` / `float` in the cfront program model (unknown functions on the CBMC back
end), (2) recursive payload enums and `HashMap` on the Rust side, (3) pointer differences in contract terms,
(4) mutable global function pointers (`cJSON_malloc` / `cJSON_free` hooks).

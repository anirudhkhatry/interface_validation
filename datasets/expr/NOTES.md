# expr (CRUST-bench) — libmapper expression parser/evaluator (out of scope)

Source: `CBench/expr/mapper_expr.{c,h}` (copied to `c/`); prescribed interface:
`RBench/expr/src/interfaces/mapper_expr.rs` (copied to `rust_interface/`). ~20 C functions (incl. debug printers).

**Nothing in scope; no slice.** Blocking constructs per function:

| C function(s) | blocking constructs |
|---|---|
| `minf`, `maxf`, `pif` | float |
| `function_lookup(const char*, int)` | strings (`strncmp`), table of string literals and `void*` function pointers |
| `expr_lex(const char**, token_t*)` | pointer to pointer, strings, `token_t` holds an anonymous union with a float member |
| `exprnode_new`, `exprnode_free`, `mapper_expr_free` | self-referential `struct _exprnode *next`, `token_t` union |
| `collapse_expr_to_left`, `mapper_expr_new_from_string`, `mapper_expr_evaluate` | all of the above, floats, `void*` vectors typed at run time by `is_float` flags |
| `trace`, `die_unless`, `printtoken`, `printexpr*`, `printstack` | variadic, I/O |

Prescribed interface: Rust enums with payloads (`MapperSignalValue::F(f32) / I32(i32)`, `TokenType`, `ExprFunc`),
`HashMap` function table, `Arc<ExprNode>` lists — none expressible in the DSL (no enums, no floats).

## Findings
* Tool gaps: float (all evaluation paths), unions, enums in the Rust interface, strings, variadic functions,
  self-referential structs.
* Interface (by reading): `expr_lex(s: Vec<&str>) -> Vec<Token>` lexes a whole token list while C lexes one token
  per call and advances `*str`; the per-call contract has no Rust counterpart (signature mismatch, not a mapping).

## CBMC back end (wave 3)

### Slice / functions
No slice: `migration.json` lists the real sources `c/mapper_expr.h`, `c/mapper_expr.c` plus
`c/cfront_shim.h` (cfront-only: defines `__GNUC__` so that cfront, which preprocesses with
`-U__GNUC__`, takes the GNU branch with the `trace` / `die_unless` macros instead of the non-C99
`static void trace(...)`; gcc / goto-cc / CBMC define `__GNUC__` themselves, so for them the file is
empty). `"backend": "cbmc"`, `N = 3`, `"cbmc": {"unwind": 31}` (the table loop has 28 iterations),
`"functions": ["function_lookup"]`. 1 of 12 C functions checked.

Not checkable (cfront drops the function, so the CBMC back end never sees it): `minf`, `maxf`, `pif`
(`float` parameters / results: "type float"); `expr_lex`, `exprnode_new`, `exprnode_free`,
`collapse_expr_to_left` (`token_t` holds an anonymous union: "declarator Union"); `trace_eval`
(variadic). `mapper_expr_new_from_string` / `mapper_expr_evaluate` / `mapper_expr_free` take or return
the opaque `mapper_expr` (`struct _mapper_expr *`, linked `exprnode` lists, `void *` vectors typed at
run time) while Rust has `MapperExpr` with `Arc` lists and the payload enum `MapperSignalValue`: no
contract can be written.

### Prescribed interface normalisations
`fn function_lookup(s: &str) -> Option<&'static FunctionEntry>` is written
`fn function_lookup(s: &str) -> Option<ExprFunc>`: an entry of the static function table is identified
by its index (name, arity and function pointer are functions of the index), so `Some(&TABLE[f])` is
represented by `Some(f)` with the fieldless enum `ExprFunc` declared as in the Rust file
(`#[repr(i32)]`, `Unknown = -1`, `Pow = 0`, ...). `(const char *s, int len)` -> `s: &str` of `len` bytes
(`StrN(s, len)`).

### Reference contracts
`reference/contracts.json`: `function_lookup` — **validated** (A: type-checks, non-vacuous, no UB,
obligation `Frame(StrN(s, len))`; B pass; D pass, all bounded: blocks <= 3, unwinding assertions hold).
5 valid findings, 0 counterexamples. The unbounded proof was attempted and crashed inside
`goto-instrument` (DFCC back trace): bounded only.

`reference/contracts_exact_match.json` (not part of the status run): the same mapping plus
obligations stating the semantics of the Rust implementation (`FUNCTION_TABLE.get(s)`, an exact match):
`Return >= 0 => len >= 1`, `Return == 0 => len == 3`, ... Refuted by CBMC: `s = "sin", len = 0` returns
`FUNC_POW` (0); with `len >= 1` required, `s = "po", len = 2` returns `FUNC_POW`. Both confirmed natively
(gcc + ASan/UBSan, `function_lookup` called from a test that includes `mapper_expr.c`):
`lookup("",0)=0`, `lookup("po",2)=0`, `lookup("s",1)=1` (sin), `lookup("asin",4)=12`.

### Faults (`reference/faults.json`): 2 / 4 rejected
| fault | verdict |
|---|---|
| alpha drops the last byte (`StrN(s, len - 1)`) | **not rejected**: CBMC finds the B counterexample, but the tool discards it because `function_table` counts as a mutable global (tool gap below) |
| alpha reads the name as `CStr(s)` | rejected by A (alpha reads past the `len`-byte region) |
| requires without `ValidRegion(s, len)` | rejected by A |
| alpha keeps only the first byte | **not rejected**, same reason as the first |

### Findings
* **C bug (prefix match), confirmed natively**: `function_lookup` compares with `strncmp(s, name, len)`,
  i.e. only the first `len` bytes of the table name: every proper prefix of a function name finds that
  function (`"p"`, `"po"` -> `pow`, `"s"` -> `sin`, `"a"` -> `abs`) and the empty identifier (`len = 0`)
  finds `pow`. The Rust table lookup is an exact match: a Rust translation with the prescribed
  `HashMap<&str, FunctionEntry>` behaves differently on such identifiers.
* **Interface/translation mismatch (by reading)**: the RBench `FUNCTION_TABLE` has 15 entries, the C
  table 28 (`asin`, `acos`, `atan`, `atan2`, `sinh`, `cosh`, `tanh`, `logb`, `exp2`, `log2`, `hypot`,
  `cbrt`, `trunc` are missing): `function_lookup("asin")` is `FUNC_ASIN` in C and `None` in Rust.
* `expr_lex` (C: one token per call, advancing `*str`) vs Rust `expr_lex(s: Vec<&str>) -> Vec<Token>`
  (whole input): signature mismatch, as noted before.

### Remaining blockers
* cfront drops functions with `float` types and with unions, so the CBMC back end cannot select them
  (`semadapt/cbmc/decls.py` reads them but is not used to build `Project.program`): 7 functions.
* Never-written file-scope tables of structs (`function_table`, with function-pointer initialisers)
  count as mutable globals (cfront only proves integer tables read-only), so every two-run
  counterexample (B, C, D) is discarded as inconclusive.
* Rust payload enums (`MapperSignalValue`, `Token`), `Arc` lists, `HashMap`: not in the DSL.

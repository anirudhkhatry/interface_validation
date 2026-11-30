# Remimu (CRUST-bench) — single-header backtracking regex engine — NO in-scope slice

Source: `CBench/Remimu/my_regex.h` (1468 lines, 3 functions: `regex_parse` ~650 lines,
`regex_match` ~560 lines, `print_regex_tokens`; the token helpers are macros
`_REGEX_SET_MASK`, `_REGEX_DO_INVERT`, `_REGEX_CHECK_MASK`, `_REGEX_PUSH_TOKEN`). Prescribed
interface: `RBench/Remimu/src/interfaces/my_regex.rs`. Files copied to `c/`, `rust_interface/`.
No `migration.json` / contracts.

## Why nothing is in scope
* `regex_parse(const char *pattern, RegexToken *tokens, int16_t *token_count, int32_t flags)`:
  NUL-terminated pattern (`strlen`), a 650-line state machine over it; Rust
  `(pattern: &str, tokens: &mut Vec<RegexToken>, token_count: &mut i16, flags) -> Result<(), i32>`
  — `&str`, and a `Vec` of structs whose `mask: [u16; 16]` is an array field (the DSL's `VecView`
  covers integer regions only).
* `regex_match(tokens, const char *text, ...)`: NUL-terminated text, local arrays of 1024
  elements and a 1024-entry rewind stack of structs (far beyond any useful bound N), `memset`
  with `0xFF`; Rust `text: &str`, `tokens: &[RegexToken]` (slice of structs).
* `print_regex_tokens`: `printf`.
* `RegexToken::set_mask` / `invert_mask` / `check_mask` / `push_to_vec`: Rust-only methods;
  in C they are macros over the local `token`, not functions.

## Findings (by inspection, not checked)
* **Interface inadequacy:** `regex_match` returns `int64_t` with three distinct failures
  (`-1` no match, `-2` out of memory / too many groups, `-3` invalid regex); the prescribed
  `-> Option<usize>` merges them into `None` (check D would reject any mapping of the return
  value). `regex_parse`'s `-1` / `-2` survive as `Err(i32)`.
* `&str` admits only UTF-8, while the engine is documented as 8-bit (`\xFF` escapes, byte
  classes): byte texts that are not UTF-8 cannot be passed through the prescribed interface.
* **C bug:** `regex_parse` reads `*token_count` before testing `if (token_count == 0)` — the NULL
  check comes after the dereference (and probably meant `*token_count == 0`).
* Tool gaps: strings (2 functions), slices/`Vec` of structs, large local arrays.

## CBMC back end (wave 3)

### Slice / functions
No slice: `migration.json` lists the real single header `c/my_regex.h` (cfront parses it unchanged:
`regex_parse`, `regex_match`, `print_regex_tokens` all get typed signatures), `"backend": "cbmc"`,
`"functions": ["regex_parse"]`, `N = 2` (first `N = 3`). 1 of 3 C functions has a contract.

### Prescribed interface normalisations
`fn regex_parse(pattern: &str, tokens: &mut Vec<RegexToken>, token_count: &mut i16, flags: i32) ->
Result<(), i32>` cannot be written: `tokens` is a `Vec` of structs (with a `[u16; 16]` array field),
and sequences of structs are a translation gap (`Slice/VecView over struct`, `translate.py`). The
reference contract is therefore a **projection** of the prescribed interface:
`fn regex_parse(pattern: &str, token_count: &mut i16, flags: i32) -> Result<(), i32>` — the Rust side
drops `tokens`, the C buffer remains an input of `*token_count` elements (`ValidRegion(tokens,
*token_count)`); `pattern` NUL-terminated -> `&str` (`CStr`); `int16_t *token_count` (capacity in, count
out) -> `&mut i16`; `0 / -1 / -2` -> `Ok(()) / Err(-1) / Err(-2)`. This is not the prescribed signature
(documented in `fixed_interfaces` and the rationale), but its checkable part.

`regex_match(tokens: &[RegexToken], text: &str, ...) -> Option<usize>`: no contract — its main input
is the token slice (sequence of structs); a projection without it would not determine the result.

### Reference contract
`regex_parse` — **inconclusive**: 1 valid finding (type check), 4 resource limits. Every CBMC run ran out
of memory (6 GB) at `N = 3` and at `N = 2` (49–84 s). Measured on the kept cover harness (`N = 2`): even
at `--unwind 3` the program has 427 121 VCC lines (the 650-line state machine of the pattern loop with
its quantifier / escape / character-class branches, each unrolled iteration copying the 38-byte
`RegexToken` and its 16-word mask), and the propositional reduction runs out of memory. The tool fixes
the unwind at `N + 3`, so neither the pattern length nor the unwinding can be lowered further.
Obligations in the contract (not decided): `Frame(CStr(pattern))`, return value in `{0, -1, -2}`,
`Return == 0 => *token_count` does not grow.

### Faults (`reference/faults.json`): 1 / 4 rejected
| fault | verdict |
|---|---|
| capacity not passed to Rust (`token_count` alpha `0`) | not rejected (B out of memory) |
| tokens buffer one element shorter than `*token_count` | not rejected (A out of memory) |
| both error codes merged (`Err(-1)` for `-2` as well) | not rejected (B / D out of memory) |
| count written back from the pre-state | rejected by A (structural: beta does not read the post-state) |

### Findings (unchanged, by reading; not decided by CBMC)
* **C bug**: `regex_parse` dereferences `token_count` (`int64_t tokens_len = *token_count;`) before its
  NULL test `if (token_count == 0)` (which probably meant `*token_count == 0`). Not reachable from the
  prescribed `&mut i16` (never NULL); the contract requires `ValidRegion(token_count, 1)`.
* **Interface inadequacy**: `regex_match` returns three different failures (`-1` no match, `-2` out of
  memory / too many groups, `-3` invalid regex), the prescribed `-> Option<usize>` merges them into `None`.
* `&str` admits only UTF-8, the engine is 8-bit (`\xFF`, byte classes).

### Remaining blockers
* Sequences of structs (`&mut Vec<RegexToken>`, `&[RegexToken]`) and fixed-size array fields
  (`[u16; 16]`) in contracts: 2 functions.
* CBMC resource limits on the parser state machine (memory); a per-function unwind lower than `N + 3`
  would be needed.
* `print_regex_tokens`: `printf` output is not an observation.

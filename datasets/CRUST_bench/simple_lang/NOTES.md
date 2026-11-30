# simple_lang (CRUST-bench) — toy lexer / parser / bytecode compiler / VM — NO in-scope slice

Source: `CBench/simple_lang/LangKernel/*.c` + `Include/*.h` (29 functions; `utils.c`'s `strndup`
only under `_WIN32`). Prescribed interface: `RBench/simple_lang/src/interfaces/*.rs`. Files
copied to `c/`, `rust_interface/`. No `migration.json` / contracts.

## Why nothing is in scope
Every function handles `char *` strings or structs that hold them:
* `Token { TokenType type; char *value; }`, `ASTNode { ...; ASTNode *left, *right; char *value; }`,
  `Instruction { OpCode opcode; char *operand; }`, `Frame { int stack[200]; int sp;
  int variables[100]; char *var_names[100]; int var_count; }` (array of `char *`).
* `lexer.c` (`tokenize`, `new_token`, `free_token`): `strlen`, `strdup`, `strndup`, `strcmp`,
  `isdigit`/`isalpha`, string literals, `exit`. `ast.c`: recursive struct pointers, `strdup`.
* `parser.c` (`parse`, `parse_statement`, `parse_expression`, `parse_primary`, `lookahead`,
  `consume`): **mutable globals** `static Token *tokens; static int pos;` (Rust `consume()` /
  `lookahead()` take no arguments either), `ASTNode **` results.
* `compiler.c`: `ASTNode **`, `char *` operands, `strdup`. `vm.c` `eval`: `atoi`, `strcmp`,
  `strdup` on `Frame.var_names`, `printf`. `misc.c`: `printf`, `FILE *`, string tables.
* Rust side: `enum TokenType` / `enum OpCode`, `String`, `&str`, `Box<ASTNode>`, `Vec<Token>`,
  `Option<String>` arrays — none in the DSL.
`init_frame` (`malloc` + two field writes) is the only function close to the subset, but its
Rust `Frame` contains `var_names: [Option<String>; 100]` and its result is a heap struct holding a
`char *[100]` array (pointers to pointers).

## Findings (by inspection, not checked)
* `eval`, `STORE_NAME`: when the variable already exists but is not the last one defined, the
  first loop stores and pops (`sp--`), then the second test
  `strcmp(var_names[var_count - 1], operand) != 0` succeeds and the variable is appended again
  with a second pop — duplicate variable and stack underflow (`let a = 1; let b = 2; a = 3;`).
* No bounds checks: `stack[++sp]` against `STAKE_LENGTH` (200), `var_count` against 100,
  `read_file` against `MAX_SOURCE_LENGTH` (2000), `tokens[index]` against `MAX_TOKEN` (200).
* `read_file` stores `fgetc` into `char ch` and compares with `EOF` (0xFF byte ends the file).
* `tokens[index] = *new_token(...)` copies and leaks every token struct.
* Tool gaps: strings / string literals / libc string functions (all 29 functions), mutable
  globals (6), pointers to pointers (`ASTNode **`, `char *[100]`), Rust enums.

## CBMC back end (wave 3)

### Slice / functions
No rewrite: `migration.json` lists the real headers and `lexer.c`, `ast.c`, `vm.c`, `misc.c` (CBMC includes them
verbatim; `parser.c` / `compiler.c` / `main.c` not needed). `"backend": "cbmc"`, `N = 3`, `"cbmc": {"unwind": 20}`
(the opcode names are up to 14 characters; at the default unwind 6 `strlen` of the literal is cut and B is vacuous).
Checked (`"functions"`): `new_token`, `new_ast_node`, `new_instruction`, `get_opcode_name`, `init_frame` — 5 of the
17 C functions of these files (29 in the project).

### Prescribed interface normalisations
* `TokenType` / `OpCode` (C enums, `int`) -> DSL fieldless enums with the C discriminants; `requires` restricts the
  C `int` to the declared range (`EnumOf` side condition).
* `const char *` -> `&str` as `CStr(p)`; `NULL` is excluded by `requires` (a `&str` has no NULL).
* Returned heap pointers (`Token *`, `ASTNode *` = RBench `Box<ASTNode>`, `Instruction *`, `Frame *`) -> the struct by
  value; `char *` fields -> `String` (`CStr`).
* `ASTNode.left/right: Option<Box<ASTNode>>`: the DSL has no recursive struct types; normalised to a one-level
  `Option<Box<ASTChild>>`, mapped to `None` (a fresh node). An obligation "the C sets them NULL" is not expressible
  (gap below).
* `Frame { stack: [i32; 200], variables: [i32; 100], var_names: [String; 100], .. }` -> `Vec<i32>` of 200 / 100
  elements; `var_names` (C `char *[100]`, pointers to pointers) dropped.
* RBench `get_opcode_name(opcode) -> String`: the returned literal copied (`CStr(Return)`).
* Not checked: `tokenize` (result is a `Token[]` terminated by a `TOKEN_EOF` token: `Vec<Token>` of structs with
  `String`s needs an element-wise map and a "find the terminator" length, neither in the DSL), `eval` (`Frame` holds
  `char *[100]`: input generation for pointers to pointers is a gap; also `atoi`, `printf`), `free_*` (Rust drop),
  `read_file` / `show_*` / `print_*` (I/O), `parser.c` (mutable globals `tokens`, `pos`; Rust `consume()` /
  `lookahead()` take no state), `compiler.c` (`ASTNode **`).

### Reference contracts (`reference/contracts.json`)
| function | status | notes |
|---|---|---|
| `new_token` | validated | A, B pass (strings bounded by N) |
| `new_ast_node` | validated | |
| `new_instruction` | validated | |
| `get_opcode_name` | **certified** | loops fully unwound at unwind 20, scalar input |
| `init_frame` | **falsified** (B) | real C problem, see Findings |

20 obligations: 19 valid, 1 counterexample (`eval/crust_status.py`, 27 s).
`reference/contracts_option.json` (not run by `crust_status`; run on a copy with matching `fixed_interfaces`):
`new_instruction` / `new_ast_node` with `Option<&str>` arguments and `Option<String>` fields
(`If(NonNull(p), Some(CStr(p)), None)`): both **validated** — the C's NULL operand / value is representable there.

### Faults (`reference/faults.json`, full reference with one function changed)
| fault | verdict |
|---|---|
| `new_token`: token type dropped (`alpha.type_ = TokenType::TOKEN_INT`) | REJECTED B |
| `new_instruction`: NULL operand admitted (requires `NonNull` dropped) | REJECTED A (`CStr(NULL)` invalid) |
| `get_opcode_name`: opcode range not required | REJECTED A (`EnumOf` outside the declared discriminants) |
| `new_ast_node`: value truncated to its first byte | REJECTED B |
4 / 4 rejected.

### Findings
* **C (uninitialised memory), B counterexample on `init_frame`**: `malloc` + two field writes; `stack[]`, `variables[]`
  and `var_names[]` stay indeterminate, so the C has no single Rust `Frame` value: two runs with equal (empty) input
  return `stack = [-2, -1, ..]` vs `[-1, -1, ..]`. Confirmed natively (gcc, glibc `MALLOC_PERTURB_`): `stack[0]` is
  `0`, `1515870810` or `-117901064` depending on the allocator's fill pattern (`native/sl_frame.c`). A Rust
  `init_frame` must pick a value (e.g. zeros); the C program never reads the slots before writing them, so this is an
  interface choice the C leaves open rather than a crash.
* **Interface problem (NULL strings)**: `compiler.c` calls `new_instruction(BINARY_ADD / BINARY_SUB, NULL)` and
  `parser.c` calls `new_ast_node(TOKEN_DIS, NULL)`; the C stores NULL. RBench's `operand: &str` / `value: &str` and the
  `String` fields cannot represent these calls (the reference must exclude NULL; the NULL-admitting fault is rejected
  by A). `Option<&str>` / `Option<String>` (contracts_option.json) is validated.
* The earlier `eval` findings (duplicate variable on re-assignment, unchecked `sp` / `var_count`) remain unchecked
  (`eval` is blocked, below).

### Remaining blockers / tool gaps
* `NonNull` of a self-referential pointer field (`ASTNode.left`, typed `void *` by the cfront front end):
  "CBMC harness: NonNull of an opaque void* context"; `ptr as usize` is a type error.
* `NullOr(p, CStr(p))`: CStr's validity side condition is not guarded by `NullOr` (A fails on `p = NULL`);
  `If(NonNull(p), Some(CStr(p)), None)` works.
* Pointers to pointers as inputs (`char *var_names[100]` in `Frame`, `ASTNode **`): `eval`, `compile_asts`, `parse`.
* Sequences of structs with strings (`Vec<Token>`, `Vec<Instruction>`): no element-wise map; NUL/EOF-terminated
  arrays have no length term.
* Mutable globals of `parser.c` with argument-less Rust functions; I/O (`printf`, `FILE`), `exit`.

# worsp (CRUST-bench) — Lisp interpreter, nothing in scope

Source: `c/worsp.c`, `c/worsp.h` (~62 functions, plus `main.c` / `repl.c`); prescribed
interface `rust_interface/worsp.rs`. No slice, no contracts.

**Why nothing is in scope**
* Every data structure is a linked structure with self-referential pointers, `char *`
  strings and `union`s (`Token { kind; Token *next; int val; char *str; }`,
  `ExpressionNode { type; union { ... } data; }`, `Object { marked; type; union { int;
  char *; ConsCell *; Function * } }`, `Env { Binding bindings[10]; Env *parent; }`). Even
  the one-line `match(struct ParseState *state, TokenKind kind)` (`state->token->kind ==
  kind`) is rejected: `struct field of type struct Token*` (probed).
* RBench uses `enum`s (`TokenKind`, `ExpressionData`, `LiteralValue`, `ObjectValue`, ...),
  `Option<Box<_>>`, `String`, `Vec`: no DSL counterpart.
* Tokeniser / parser: `isspace`, `isdigit`, `strncpy`, `malloc` per token; evaluator:
  mark-and-sweep GC over a `malloc`'d pool with a bitmap, `char **` parameter names,
  `sprintf` in `stringifyObject`.

## Findings (by inspection)
* C bug: `initEnv` clears only `bindings[0]` and the binding scans (`while
  (env->bindings[i].symbol_name != NULL) i++;`, lines 403, 868, 1050, 1063 of `worsp.c`)
  have no bound: an environment created by `malloc` + `initEnv` has uninitialised
  `bindings[1..9]`, and the 11th definition writes past `bindings[MAX_BINDINGS]`. The
  insertion also `malloc`s a `Binding` only to copy it (leak). RBench keeps
  `[Binding; MAX_BINDINGS]`, so a faithful Rust port inherits the capacity limit (as a panic).
* C bug: `stringifyObject` sizes the buffer with `(int)log10(obj->int_value) + 1`; for a
  negative integer `log10` is NaN (the `int` conversion is UB, in practice `INT_MIN`), and
  even for a correct digit count the `'-'` sign is not counted, so `sprintf("%d")` overflows
  the buffer. RBench `stringify_object(&Object) -> String` has no such limit.
* Tool gaps: self-referential / `char *` struct fields, unions, Rust enums and `Box`.

## CBMC back end (wave 3)

Run: `SEMADAPT_CBMC_MEM_MB=6000 PYTHONPATH=. python3 eval/crust_status.py --jobs 1 --out /tmp/w3_7 datasets/worsp` (11 s).

**Slice / functions.** No slice: `sources` = `c/worsp.h`, `c/worsp.c` (not `main.c` / `repl.c`); `"backend": "cbmc"`,
`N = 2`, `"cbmc": {"unwind": 52}` (the 50-entry bitmap loop). cfront now loads all 62 functions of `worsp.c`
(structs with unions are typed as `void*`). `"functions": ["match", "initAllocator", "initEnv"]` (3 of the 10 RBench
functions).

**Prescribed interface normalisations** (rationale per function)
* `match_token(state: &mut ParseState, kind: TokenKind) -> i32`: `TokenKind` as a fieldless enum (`EnumOf`);
  `ParseState` flattened to the head token (`token_kind`, `token_val`) and `pos`, with `requires` a non-empty list
  (C dereferences `state->token` unconditionally). The rest of the `Option<Box<Token>>` chain and `str: String` are
  not expressible.
* `init_allocator() -> AllocatorContext`: flattened `{ gc_less_mode, stack_top, free_bitmap: Vec<u8> (50) }`;
  `memory_pool` and the stack's `objects` (uninitialised in C) are not expressible.
* `init_env(env: &mut Env)`: only what the C writes: `bindings[0].symbol_name` / `.value` NULL and `parent` NULL,
  as presence flags.

**Reference contracts**: 14 findings — 6 valid, 8 unsupported. `initAllocator` **certified** (no inputs, loop fully
unwound). `match` inconclusive: "struct field x.state[0].token[0].next of type void*" (the self-referential
`struct Token *next` is typed `void*`; deeper pointer chains are a gap anyway). `initEnv` inconclusive: "struct field
x.env[0].bindings[0].value of type void*" (`struct Object` contains an anonymous union).

**Faults**: 1 / 3 rejected — `free_bitmap` read as 64 bytes: REJECTED A (outside the struct); `stack_top` copied
from `gc_less_mode`: accepted (no D without entry points); `match_token` kind read from the token: undecided
(unsupported harness).

**Findings**
* **C bug (confirmed natively, UBSan "index 50 out of bounds for type 'Object *[50]'")**: `isFullObjectStack`
  tests `stack->top == OBJECT_NUMBER`, but `top` is the index of the last element: the 51st `pushObjectStack`
  passes the check and writes `objects[50]`, one past the array (into `top` itself). Should be
  `OBJECT_NUMBER - 1`. `pushObjectStack` has no RBench counterpart, so the checker does not reach it.
* `initAllocator` does not check its three `malloc`s: with `"cbmc": {"malloc_may_fail": true}` check A reports
  "dereference failure: pointer NULL in context->memory_pool (worsp.c:337)". RBench returns `AllocatorContext` by
  value (allocation failure aborts in Rust), so the reference keeps the default (allocations succeed).
* Interface: RBench `AllocatorContext.memory_pool: Option<Box<Object>>` is **one** object, C's pool holds
  `OBJECT_NUMBER = 50` objects addressed by index (`object - context->memory_pool`); `Binding.symbol_name: String`
  cannot represent the C's NULL end-of-bindings sentinel. The earlier findings (`initEnv` leaves bindings[1..9]
  uninitialised and the binding scans are unbounded; `stringifyObject` buffer sizing with `log10`) stand; neither is
  reachable (`struct Object` inputs cannot be generated).

**Remaining blockers**: `void*`-typed struct fields (self-referential structs and structs containing unions, as cfront
types them) in the CBMC input generation; Rust payload enums (`ExpressionData`, `LiteralValue`, `ObjectValue`),
`Option<Box<_>>` chains, `String` struct fields, arrays of structs (`[Binding; 10]`); the parser / evaluator
build linked structures (outputs not expressible).

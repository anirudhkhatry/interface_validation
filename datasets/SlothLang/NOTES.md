# SlothLang (CRUST-bench) — stack VM for an esoteric language — NO in-scope slice

Source: `CBench/SlothLang/` (`slothvm.c`: `execute`; `lib/stack.c`: 7 stack functions;
`parser.c`: 4; `lib/throw.c`: 2; `sloth.c`: `main`; 15 functions). Prescribed interface:
`RBench/SlothLang/src/interfaces/*.rs`. C and Rust files copied to `c/`, `rust_interface/`.
No `migration.json` / contracts: nothing is inside the modelled subset with a usable Rust
counterpart.

## Why nothing is in scope (probed with the front end on a scratch copy)
* `lib/stack.c` (`sstack_new`, `spush`, `spop`, `speek`, `sstack_empty`, `sprint`,
  `sstack_free`): a linked list `struct list_node { int data; struct list_node *next; }` behind
  `struct stack_header { list *top, *bottom; }`. Front end: `unsupported: struct field of type
  struct list_node*` (pointer fields must point to integers or structs of integers) and
  `heap block used as struct stack_header*`. Rust side: methods on `Stack` with
  `Option<Box<ListNode>>` fields — not expressible in the DSL (no `Option<Box<_>>`, no `self`).
* `execute`: builds and drives that stack (same unsupported constructs), plus `printf`/`scanf`
  I/O and `raise` via `mathErr`/`opErr`; Rust `execute(sbin: &mut Option<SlothProgram>)` with
  `codes: Vec<u8>` inside an `Option`.
* `parser.c` (`parse`, `readline`, `progLen`, `freeProgram`): `FILE *`, `fgetc`, `realloc`,
  strings; Rust `&str` / `std::fs::File`.
* `lib/throw.c` (`mathErr`, `opErr`): `fprintf`, `raise(SIGFPE/SIGILL)`, `&str`.

## Findings (by inspection, not checked)
* `spop` on an empty stack reads the sentinel node's uninitialised `data` and sets `top` to the
  sentinel's uninitialised `next`; `execute` pops without checking (`ADD` with < 2 operands,
  `EXIT` is the only checked case). The RBench `Stack::pop() -> Option<i32>` makes emptiness
  explicit, so a faithful contract would need `None` where the C has undefined behaviour.
* `readline` stores `fgetc` into a `char` and stops at `-1`, so a `0xFF` byte ends the line (EOF
  confusion); `progLen` likewise.
* Tool gaps: recursive struct pointer fields (linked lists) — 8 functions; `FILE *` I/O, `realloc`,
  strings, `raise` — 7 functions.

## CBMC back end (wave 3)

### Slice / functions
No slice: `migration.json` lists the real sources (`c/lib/stack.{h,c}`, `c/lib/throw.{h,c}`,
`c/slothvm.{h,c}`, `c/parser.{h,c}`; headers first so cfront sees the typedefs), `"backend":
"cbmc"`, **`N = 3`**, `"functions": ["execute", "freeProgram", "mathErr", "opErr"]` (4 of the
14 C functions cfront reads; `main` in `sloth.c` and `tests.c` are not included). All 14 parse
with cfront now (`FILE *` becomes `void *`).

`N = 3` is forced: at `N = 4, 5, 6` every `execute` harness stops with CBMC's "too many addressed
objects: maximum number of objects is set to 2^n=256 (with n=8)" (each unrolled `spush`/`sstack_new`
`malloc` and every string literal of the inlined `printf`/`scanf`/`opErr` calls is an object), which
the runner reports as "cbmc ran out of memory (exit 6)". By hand with `--object-bits 10` the
`N = 4` cover run passes in 74 s; `--object-bits 12` at `N = 6` really runs out of memory (6 GB).

### Prescribed interface normalisations
* `execute(sbin: &mut Option<SlothProgram>) -> i32`: `alpha.sbin = NullOr(sbin, SlothProgram {
  codes: VecView(sbin.codes, 3), pc: sbin.pc })`, `beta_post` the same in `Post`, obligations
  `Frame(Slice(sbin.codes, 3))`, `Frame(sbin.pc)`. **`struct sloth_program` has no length**: the
  Rust `Vec<u8>` length is not a function of the C state, so the contract fixes it to `N = 3`
  bytes (`ValidRegion(sbin.codes, 3)`).
* Domain of `execute`: a disjunction over the code bytes (`*Offset(sbin.codes, i)`) admitting the
  well-formed programs that fit in 3 bytes: `EXIT ..` (returns 0) and `PUSH a EXIT` (returns a)
  (`reference/make_contracts.py L` also generates `DUP`, `ADD/SUB/MULT/DIV`, `GOTO` shapes for
  4–6 bytes, unusable because of the object limit). Excluded: programs
  that pop an empty stack, divide by zero, do I/O (`INP`/`OUT`), or run off the end of the code —
  all undefined behaviour or process aborts in C (see Findings).
* `freeProgram(P)` → `free_program(_program: Option<SlothProgram>)` (C name kept as the key;
  `NullOr(P, ..)`, `P != NULL` required because the C dereferences it).
* `mathErr(char *)` / `opErr(char *, uint8_t)` → `math_err(msg: &str)` / `op_err(type_: &str,
  code: u8)` with `CStr`; NULL (accepted by the C) has no `&str` counterpart and is excluded.
* Not mapped: `Stack` / `ListNode` (`sstack_new`, `spush`, `spop`, `speek`, `sstack_empty`,
  `sprint`, `sstack_free`): the prescribed `struct ListNode { next: Option<Box<ListNode>> }` is a
  recursive struct, which `parse_struct_decls` rejects (`unknown type 'ListNode'`), and the C list
  ends in an uninitialised sentinel node that has no Rust counterpart. `parse` / `readline` /
  `progLen`: `&str` file names, `std::fs::File`, `FILE *` I/O.

### Reference contracts (`reference/contracts.json`; `eval/crust_status.py`, 926 s with faults)
Obligations: **11 valid, 0 counterexamples, 3 timeouts, 12 unsupported.**

| function | status | why |
|---|---|---|
| `freeProgram` | **validated** | A, B, D pass (bounded: blocks ≤ 3); the unbounded proof stage fails to compile (`slothvm.c: fatal error: lib/stack.h: No such file or directory` — the proof copies the sources into one flat temp dir) |
| `execute` | inconclusive | A: type check and non-vacuity pass; "D excludes undefined behaviour" **times out** at the tool's 120 s (by hand, same harness, no time limit: `0 of 573 failed`, unwinding assertions hold, 214 s); B and D-entry: object limit (exit 6, reported as out of memory) |
| `mathErr` | inconclusive | the C calls `raise`, which has no body in CBMC's library (A reads/obligations, B, D unsupported) |
| `opErr` | inconclusive | same |

D-cuts `mathErr@execute`, `opErr@execute` (6 sites): unsupported ("input blocks with pointers inside
are not re-run yet").

### Faults (`reference/faults.json`, 4, full contract sets with one function changed)
| fault | verdict |
|---|---|
| `execute`: program bytes cut to `VecView(sbin.codes, 1)` | not rejected (B: object limit) |
| `execute`: result narrowed to its low byte (`(Return as u8) as i32`) | not rejected (D: object limit; within the `N = 3` domain results are bytes anyway) |
| `execute`: `pc` field taken from the first code byte | not rejected (B/D undecided; `pc` is unused by the C, so this is also information-free) |
| `execute`: well-formedness precondition dropped | not rejected (the A UB run, which would show the stack underflow below, times out at 120 s) |

**0 / 4 rejected — all undecided, none accepted on a decided check.**

### Findings (confirmed natively with gcc + ASan/UBSan, `native/`)
* **Stack underflow** (`native/underflow.c`, program `ADD EXIT`): `spop` on the empty stack reads
  the sentinel, sets `top` to the sentinel's uninitialised `next` and frees the sentinel; the
  second `spop` dereferences garbage (ASan: SEGV in `spop` at `stack.c:40`, UBSan misaligned
  `0xbebebebebebebebe`). Rust `Stack::pop() -> Option<i32>` makes emptiness explicit; the C
  `execute` never checks it.
* **No `EXIT`** (`native/no_exit.c`, program `PUSH 7`): `execute` reads past the code buffer
  (ASan heap-buffer-overflow at `slothvm.c:17`). The Rust `Vec<u8>` would panic on the index.
* `parse` never sets `S->pc` (uninitialised field handed to the caller); `execute` ignores it.
* Interface: `struct sloth_program` carries no code length, while `SlothProgram.codes: Vec<u8>`
  does — the length (`progLen * 3`, computed in `parse`) is lost in C.
* Unchanged from the first pass: `readline` / `progLen` EOF confusion with `char c`.

### Remaining blockers
CBMC object limit / no `--object-bits` option (execute at any useful `N`); 120 s timeout (execute
A); bodiless `raise` (mathErr, opErr, error paths of execute); recursive `Option<Box<Self>>`
structs (7 stack functions); `FILE *` / `std::fs::File` (3 parser functions); proof stage loses
subdirectory includes.

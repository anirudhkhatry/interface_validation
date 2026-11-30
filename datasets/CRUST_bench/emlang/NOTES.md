# emlang (CRUST-bench) — nothing in scope

Source: `c/{data,stack,em,env,parser,utils}.c` (~43 functions, `main.c` excluded); prescribed
interface: `rust_interface/*.rs`.

## Slice
None.

## Excluded (blocking constructs)
* `data_t` is a tagged **union** (`union { int64_t int_; char *str; } as`): every function that
  takes, returns or stores a `data_t` (`data_new*`, all of `stack.c`, `em.c`, `env.c`) is
  rejected by the front end (`CUnsupported: type Union`); checked on `data_new_int`.
* On the Rust side `Data` is `{ dtype: DataType, value: DataValue }` with Rust **enums**
  (`DataValue::Int(i64) | Str(String)`) and `Stack.buf: Vec<data::Data>`: not expressible in
  the DSL (struct fields must be integers / structs / `Vec` of integers).
* `stack_push`, `stack_add_popped`, `program_push`: `realloc`; `stack_gc` / `stack_destroy`:
  `free` of strings referenced from the stack; `stack_pop` returns `Option<Data>` in Rust.
* `parser.c`: character-stream lexer over `char *` strings and files; `utils.c`
  `strcpy_to_heap`: `strlen`/`strcpy`; `data_type_to_cstr` / `em_type_to_cstr` /
  `runtime_err_to_cstr`: tables of string literals.
* `env.c` `env_run`: interpreter loop over `em_t` (embeds `data_t`), printing.

## Findings
* Interface remark (not checked): RBench `Stack::pop(&mut self) -> Option<data::Data>` merges
  the C status (`-1` on underflow) and the `data_t *ret` out-parameter (which may be NULL) —
  the natural Option encoding; `Stack::dup/swap -> i32` keep the C status codes.
* Tool gaps: unions; Rust enums with payloads; `realloc`; strings.

## CBMC back end (wave 3)

### Slice / functions
`migration.json` sources: the unchanged headers `utils.h`, `data.h`, `stack.h`, `utils.c`, `data.c`, `stack.c`, plus
`wrap/emlang_flat.c` (one translation unit). `data_t` (tagged union) and `stack_t` (array of `data_t`) cannot be
harness inputs/outputs (the front end rejects unions; CBMC sequences hold integers only), so wrappers convert a flat
representation to the real values, call the unchanged C, and convert back:
`data_t <-> struct data_flat { type, int_, str }` (only the member selected by `type` is read/written);
`stack_t <-> struct stack_flat`: parallel arrays `types[cap]`, `ints[cap]`, `strs[cap]` (string pointers as
`uintptr_t` tokens — dup / swap / pop only copy them) and `popped_strs`, `popped_marked`.
`"backend": "cbmc"`, `N = 3`. Checked: `strcpy_to_heap`, `data_new`, `data_new_int`, `data_new_str`, `stack_dup`,
`stack_swap`, `stack_pop` — 7 of the 45 C functions (via 6 wrappers + 1 direct).

### Prescribed interface normalisations
* `fn strcpy_to_heap(s: &str) -> String`: `CStr` in, `CStr(Return)` out (direct, no wrapper).
* `Data { dtype: DataType, value: DataValue }` with the payload enum `DataValue::{Int(i64), Str(String)}` ->
  `Data { dtype: DataType, int_: Option<i64>, str_: Option<String> }` (exactly the one of `dtype` is `Some`);
  `DataType` a fieldless enum (`Int = 0, Str = 1`).
* `Stack { buf: Vec<Data>, cap, size, popped: Vec<Popped>, .. }` -> `Stack { types: Vec<i32>, ints: Vec<i64>,
  strs: Vec<usize>, cap, size, popped: Vec<usize>, popped_cap, popped_size }` over the `size` live entries
  (struct-of-arrays; strings as identity tokens); `&mut self` -> `self_: &mut Stack`.
* `Stack::pop(&mut self) -> Option<Data>`: the C status (`-1` on underflow) and the `data_t *ret` out-parameter merged
  (`DataTok`: the string as its token).
* `requires`: `cap >= 1` (doubling from 0 stays 0), `size <= cap`, valid arrays, entry types in {0, 1};
  `data_new_str`: non-NULL (the C asserts). Bound for CBMC on `dup` / `pop`: no buffer growth.
* Not checked: `stack_new/push/shrink_to/clear/destroy/gc`, `program_*`, `em_*`, `env_*` (embed `data_t` in
  structs/arrays; `env_run` interpreter loop + printing), `parser_*` (`parser_t` holds `char tok[1024]` and a
  `program_t` of `em_t` with `data_t`; file I/O), `*_to_cstr` (RBench `Display` impls), `data_fprintf` (I/O).

### Reference contracts
| function | status | notes |
|---|---|---|
| `strcpy_to_heap` | validated | |
| `data_new_int` | **certified** | |
| `data_new_str` | validated | |
| `data_new` | **falsified** (A obligation) | interface problem, below |
| `stack_swap` | **falsified** (A, undefined behaviour) | real C bug, below |
| `stack_dup`, `stack_pop` | inconclusive | CBMC out of memory at 6 GB (propositional reduction, ~20 s) — not caused by `realloc` or the wrapper's growth path (both removed in experiments); `stack_swap`, which never calls `stack_push` / `stack_add_popped`, is decided |
26 obligations: 18 valid, 2 counterexamples, 6 timeouts (1002 s with faults).

### Faults
| fault | verdict |
|---|---|
| `strcpy_to_heap`: Rust input drops the last character | accepted — **undecided B**: CBMC finds the two runs, but discards them: the read-only table `data_type_to_cstr_map` counts as a mutable global (tool gap below) |
| `data_new_int`: value narrowed to 32 bits on the way in | accepted — same |
| `data_new_str`: NULL admitted (the C's assert dropped) | REJECTED A |
| `stack_swap`: post-state from the pre-state | REJECTED A |
2 / 4 rejected; the 2 accepted are B refutations found by CBMC and discarded by the mutable-globals rule.

### Findings
* **C bug (CBMC + native)**: `stack_swap` / `stack_dup` check `off + 1 > stack->size`; `off = SIZE_MAX` wraps to 0,
  the check passes, and `stack->buf[size - off - 1] = stack->buf[size]` is read (swap also writes it): one past the
  live entries, out of bounds when `size == cap`. CBMC: "dereference failure: pointer outside object bounds in
  stack->buf[...] in stack_swap, stack.c:83" with `cap = size = 2, off = 18446744073709551615`. Native: gcc + ASan,
  `stack_swap(&s, SIZE_MAX)` on a full 2-entry stack -> heap-buffer-overflow READ at stack.c:83
  (`native/em_swap.c`). Rust's `off + 1` would panic (debug) instead.
* **C bug (native only; `stack_gc` is not checked)**: the inner loop of `stack_gc` shadows `i` and compares
  `buf[i].as.str` with `popped[i].str` for the *same* index, instead of every stack entry against every popped
  string; a popped string still referenced elsewhere on the stack is freed. `push 7; push "abc"; dup 0; pop; gc`
  then printing the top -> ASan heap-use-after-free (`native/em_gc.c`). The same loop also reads
  `buf[j]` for `j < popped_size`, possibly beyond `size` / `cap`.
* **Interface problem (A counterexample on `data_new`)**: `data_new(DATA_STR)` returns a zero union, i.e. a `Str`
  with a NULL string; RBench's `DataValue::Str(String)` cannot represent it (obligation "a Str value has a string"
  fails on `type = 1`).
* `data_new_str` stores the caller's pointer (no copy); RBench `new_str(val: String)` takes ownership. `dup`
  shares one heap string between two entries (the root of the `gc` bug); a Rust `Data: Clone` would copy.

### Remaining blockers / tool gaps
* **Read-only table counted as mutable global**: `static const char *data_type_to_cstr_map[] = { [DATA_INT] =
  "int", .. }` (never written) is in the front end's mutable globals, so every B counterexample in the entry is
  discarded ("program has mutable globals (data_type_to_cstr_map)").
* Unions in the front end (all `data_t` functions need the flat wrapper); sequences of structs (no `Vec<Data>`,
  `Vec<Popped>`), pointers to pointers / arrays of strings as harness inputs.
* CBMC memory on `stack_dup` / `stack_pop` (above); `stack_gc` needs aliasing between stack and popped strings,
  which the harness never generates (separate blocks per pointer).

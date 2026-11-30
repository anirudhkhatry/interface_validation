# coroutine (CRUST-bench) — ucontext-based asymmetric coroutines (cloudwu/coroutine)

Source: `CBench/coroutine/src/coroutine.c` (11 functions incl. 4 static helpers). Prescribed
interface: `RBench/coroutine/src/interfaces/coroutine.rs`.

## Essentially out of scope
`struct schedule` holds `char stack[1 MiB]`, a `ucontext_t` and `struct coroutine **co` (an array
of pointers); `struct coroutine` holds a function pointer, `void *ud`, a `ucontext_t` and a heap
stack. Every function except `coroutine_running` dereferences `co[id]` (pointer to pointer) or
uses `getcontext` / `makecontext` / `swapcontext`, `realloc`, `memcpy` of the machine stack,
pointer subtraction between a local and the shared stack (`_save_stack`). Front-end results:
* verbatim struct: `C parse error: before: ucontext_t` (libc type, includes stripped);
* with `ucontext_t` replaced by an `int`: `unsupported: struct field of type void**` (`co`).
The Rust side is equally outside the DSL: `Box<[u8]>`, `Vec<Option<Box<Coroutine>>>`,
`Box<dyn Any>`, `fn(&mut Schedule, &mut dyn Any)`.

## Slice (`slice/coroutine_slice.c`) — projected
`coroutine_running` (verbatim body) on `struct schedule` **projected** to its integer fields
`nco, cap, running`; Rust `Schedule` projected likewise (`nco: usize, cap: usize, running: i32`).
1 of 11 functions. This exercises only the field read and the `int` → `usize` change of `nco`/`cap`
(`requires S.nco >= 0 && S.cap >= 0`).

## Excluded
`coroutine_open` / `_co_new` (malloc + memset of a pointer array), `coroutine_close` /
`_co_delete` (loop over `co[i]`), `coroutine_new` (`realloc`, `co[id]`), `coroutine_resume`,
`coroutine_yield`, `mainfunc`, `_save_stack` (ucontext, stack copying), `coroutine_status`
(`S->co[id]->status`: pointer to pointer).

## Reference contracts (N = 2)
5 obligations, all valid; `coroutine_running` **certified**.

## Faults
| fault | verdict |
|---|---|
| `running` read from `nco` | rejected by B |
| result declared `usize` | rejected by A (prescribed signature) |

## Findings
* Interface note: RBench makes `nco`/`cap` `usize` while C uses `int` (fine, never negative), and
  `running: i32` keeps the C sentinel `-1` instead of an `Option<usize>`.
* `coroutine_status` / `coroutine_resume` bound `id` only by `assert`, so with `NDEBUG` an
  out-of-range id reads outside `co` — not checked (out of the subset).
* Tool gaps: libc `ucontext_t` (parse error), pointer-to-pointer struct fields (10 functions),
  `realloc`.

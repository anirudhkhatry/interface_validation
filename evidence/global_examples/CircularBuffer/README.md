# CircularBuffer: the encoding of "empty"

A fixed-capacity byte ring buffer (`c_src/circular_buffer.{c,h}`): `Create`, `Reset`,
`Push`, `Pop`, `Read`, `GetDataSize`. C encodes "empty" as offsets `SIZE_MAX` and
relies on `size_t` wrap-around. CRUST-bench **fixes the body of `new()`** with offsets
0, so `new`, `reset`, `push` and `pop` must agree on a different convention.

## C conventions

| C (`circular_buffer.c`) | fixes |
|---|---|
| `Reset`: `headOffset = tailOffset = -1; dataSize = 0` (:42-47), called by `Create` (:29) | empty = both offsets `SIZE_MAX` |
| `Push`: writes at `tailOffset + 1` (:84) | relies on `SIZE_MAX + 1 == 0` |
| `Push`: `if (headOffset == -1) headOffset = 0` (:110-111) | recognizes empty by the offsets |
| `inter_circularBuffer_read`: offsets back to `-1` when drained (:150-154, :184-188) | pop re-creates the `SIZE_MAX` encoding |

RBench (`given_crustbench/circular_buffer.rs:10-18`):
`CircularBuffer { size, data_size: 0, tail_offset: 0, head_offset: 0, buffer: vec![0; size] }`.
Offsets are private; RBench's test sees only data sizes and popped bytes.

`common/faithful_core.rs` is a line-by-line Rust port of C's push/pop (`wrapping_*`
where C wraps); every variant below shares it and differs only in rule and adapter.

## Interfaces and adapters

| case | rule | verdict |
|---|---|---|
| `good_interfaces/empty_by_data_size.rs` | empty ⇔ `data_size == 0`; otherwise offsets = C's | **good**: the fixed `new()` and C's reset/pop now agree on empty |
| `bad_interfaces/identity_fields/` | every Rust field = the C field | **bad**: `new()`'s state means "one byte at index 0"; the first push reports one byte too many. **Good adapter** `normalize_empty` (empty ⇒ offsets MAX, on entry to push): right for every state reaching push. **Bad adapter** `shift_offsets` (subtract 1 on every push): right only for new → push, corrupts all other states |

## CBMC results (`checks/`)

`circular_buffer_empty.c` runs one arbitrary 3-operation sequence (push / pop / reset,
any lengths and bytes) on C from `Create` and on the Rust model from RBench's `new()`
state, and compares every data size and popped byte. Capacity 4.

| command | adapter | result |
|---|---|---|
| `cbmc circular_buffer_empty.c -DADAPTER=0 --unwind 8 --no-malloc-may-fail` | identity | **fail**: `push 0; push 0; push 1` → data size 2, C says 1 (≈35 s) |
| `… -DADAPTER=1` | subtract 1 | **fail**: out-of-bounds `memcpy` in push |
| `… -DADAPTER=2` | `normalize_empty` | **pass**, also with `--unwind 9 --unwinding-assertions` (≈35 s) |

`circular_buffer_charbuf.c` is the C with `void *buffer` → `char *buffer` (CBMC cannot
index `void *`); nothing else differs.

## Why it needs a global check

- The bug appears only for the sequence `new(); push(..)`: `new()` is fixed by the
  benchmark and `push` is correct for C's empty state. Both pass their own tests.
- Several producers of the state (new, reset, drained pop, push) use different
  encodings; an adapter fitted to one flow breaks the others.
- RBench's test fails at its first assertion (data size 4, C says 3) without naming
  `new`, `push` or `pop`.

## Ensuring global consistency

1. Write the state rule once and assert it on entry and exit of every method
   (`debug_assert!(self.invariant())`).
2. Use one `is_empty()` everywhere, or encode empty in the type
   (`offsets: Option<(usize, usize)>`).
3. Align every method to the convention the benchmark fixes (`new()`); map to C's
   encoding only where C's logic needs it.
4. Check call sequences, starting from every way of producing an empty buffer
   (new, reset, drained pop), by bounded model checking or differential testing.
5. Verify an adapter against every producer of the state.

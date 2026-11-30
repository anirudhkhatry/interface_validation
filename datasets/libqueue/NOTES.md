# libqueue (CRUST-bench) — generic FIFO queue over a singly linked list (out of scope)

Source: `CBench/libqueue/src/queue.c`, `include/queue.h` (copied to `c/`); prescribed interface:
`RBench/libqueue/src/interfaces/queue.rs` (copied to `rust_interface/`). 7 C functions.

## Slice (attempted; `slice/libqueue_slice.c`)
`queue_new`, `queue_empty` (verbatim; `u_int32_t` from `sys/types.h` inlined), the only two functions that
touch the `queue_t` header alone. Reference contracts in `reference/contracts.json` (`struct Queue { size: usize }`,
`fn new() -> Queue` for the out-parameter constructor, `fn is_empty(queue: &Queue) -> bool`).

**Result: every C-side obligation is `unsupported`** (2 valid type checks, 8 unsupported; both functions
inconclusive): `queue_t` has fields `queue_node_t *head, *tail`, and `queue_node_t` is self-referential
(`struct queue_node_t *next`) and holds `void *value`. The front end rejects the struct as soon as an input of type
`queue_t *` is created (`unsupported: struct field of type struct queue_node_t*`), even though neither function
dereferences `head`/`tail`. No faults were written (they would all be unsupported too).

## Excluded
* `queue_push`, `queue_pop`, `queue_front`, `queue_back`, `queue_free`: walk/allocate nodes (self-referential
  struct pointers, pointers stored in heap nodes, `void *` payload field, `free` in a loop).

## Prescribed interface
`Queue<T>` is generic, `head: Option<Box<QueueNode<T>>>`, `tail: Option<*mut QueueNode<T>>` (raw pointer);
`pop -> Option<T>`, `front/back -> Option<&T>`. The DSL has no generic types, `Box`, raw pointers or references in
return position; `Queue` was normalised to its `size` field (head/tail have no DSL counterpart). `size` is
`usize` in Rust, `u_int32_t` in C (widening cast in alpha).

## Findings
* Tool gap (blocking): structs with self-referential pointer fields / `void *` fields (all 7 functions).
* Interface: `queue_pop`/`front`/`back` return `NULL` both for "empty queue" and for a stored `NULL` value; the
  Rust `Option<T>` distinguishes them (Rust is more precise; a C caller that pushes NULL cannot tell). `queue_free`
  frees nodes but leaves `head`/`tail`/`size` dangling — a later `queue_empty` returns false on a freed queue.

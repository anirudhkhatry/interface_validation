# CircularBuffer (CRUST-bench) — byte ring buffer

Source: CBench/CircularBuffer/src/circular_buffer.{c,h} (12 functions); prescribed interface:
RBench/CircularBuffer/src/interfaces/circular_buffer.rs.

## Slice (`slice/circular_buffer_slice.c`, verbatim + `//@ requires`)
`struct s_circularBuffer`, `typedef ... CircularBuffer`, `CircularBufferReset`,
`CircularBufferGetCapacity`, `CircularBufferGetSize`, `CircularBufferGetDataSize`. 4 of 12 functions:
the only ones that do not touch the data buffer.

## Excluded
* `CircularBufferCreate`: one `malloc` holds the struct *and* the data (`p + sizeof(struct ..)` on a
  `void *`), so `buffer` points into the struct's own block.
* `CircularBufferPush`, `inter_circularBuffer_read`, `CircularBufferPop`, `CircularBufferRead`:
  `memcpy` through `void *buffer` / `void *src` / `void *dataOut` with `&cBuf->buffer[i]` (indexing a
  `void *`, a GNU extension) and `pSrc + n` on `void *`.
* `CircularBufferFree` (free; Rust `free(self)` = drop), `CircularBufferPrint` (sprintf / printf).

## Prescribed interface (normalisation)
Methods are written as free functions with an explicit receiver `self_` (`&self` -> `self_: &CircularBuffer`,
`&mut self` -> `self_: &mut CircularBuffer`); the DSL has no `self`. The Rust struct
`CircularBuffer { size, data_size, tail_offset, head_offset, buffer: Vec<u8> }` is used as is; the
mapping keeps the C offsets as stored (the C uses `(size_t)-1` as the "empty" sentinel, the Rust `new`
starts them at 0 — a private representation choice).

## Reference contracts
`reference/contracts.json` (faithful, maps `buffer` as `VecView(cBuf.buffer, cBuf.size, cBuf.size)`):
4 counterexamples, all structural (check A type check): `VecView needs a pointer to integers` — the field
is `void *`. All 4 functions falsified **by the DSL gap**, not by the mapping.
`reference/contracts_nobuffer.json` (diagnostic only, drops `buffer` from the Rust struct, which is not
faithful): the C itself is then rejected: `CUnsupported: struct field of type void*` for every check
(4 inconclusive). So nothing in this project is checkable.

## Faults (`reference/faults.json`)
| fault | result |
|---|---|
| `get_data_size`: `data_size` and `size` swapped | undecided (same structural failure as the reference) |
| `reset`: post-state from `Pre` | undecided (same structural failure) |

## Findings
* C note (by inspection): the empty state is `headOffset = tailOffset = (size_t)-1`, so `Push` on an empty
  buffer relies on unsigned wrap-around (`tailOffset + writableLen < size`, `&buffer[tailOffset + 1]`);
  defined in C, but a Rust port with `usize` and overflow checks panics unless it changes the
  representation (as the RBench `new` does, starting the offsets at 0).
* Interface: `read(&self, ..)` is right (C `Read` does not move the head); `inter_read(&mut self, ..,
  reset_head: bool)` mirrors the C flag; `push(&mut self, src: &[u8], length: usize)` keeps a redundant
  length next to the slice.
* Tool gaps: `void *` struct field (data buffer) — 12/12 functions; `void *` arithmetic / indexing;
  struct and payload in one allocation.

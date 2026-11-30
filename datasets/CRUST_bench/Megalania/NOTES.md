# Megalania (CRUST-bench) — LZMA packet constructors and encoder-state updates

Source: `CBench/Megalania/src/*.c` (~95 functions, an LZMA compressor that searches packet
sequences). Prescribed interface: `RBench/Megalania/src/interfaces/*.rs`.

## Slice (`slice/megalania_slice.c`)
Function bodies verbatim: `lzma_packet_cmp`, `literal_packet`, `match_packet`, `short_rep_packet`,
`long_rep_packet` (lzma_packet.c), `lzma_state_update_ctx_state`, `lzma_state_push_distance`,
`lzma_state_promote_distance_at` (lzma_state.c), `packet_slab_memory_usage` (packet_slab.c) —
9 functions, no calls between them (no edges).
Types: `LZMAPacket`, `LZMAProperties` verbatim; **`LZMAState` projected** onto
`properties, ctx_state, dists[4], position`: the fields `const uint8_t *data`, `size_t data_size`
and `LZMAProbabilityModel probs` are removed (probs contains 2-D arrays `Prob low_coder[16][8]`,
which the front end would turn into pointers to pointers). None of the three sliced
`lzma_state_*` functions reads them, so their behaviour is unchanged.

## Excluded
* `lzma_state_init`, `lzma_state_init_probs`: write the probability model (2-D arrays; the
  `(Prob*)probs` reinterpretation of a struct as an array is type punning).
* `packet_slab_size`, `packet_slab_count`: in scope on the C side, but the Rust
  `PacketSlab { packets: Vec<LZMAPacket> }` needs `VecView` over a region of **structs** — the DSL
  only has `VecView` / `Slice` over integer regions ("VecView needs a pointer to integers").
  (`packet_slab_count` also loops forever if a packet has `len == 0`.)
* `max_heap_*`: `MaxHeap` stores a function pointer and a `void *` in the struct; Rust side
  `Box<dyn Fn(u32, u32) -> i32>` and methods on `self`.
* `probability_model.c`, `range_encoder.c`, `lzma_header_encoder.c`, `lzma_packet_encoder.c`:
  `EncoderInterface` / `OutputInterface` structs of function pointers (Rust `&mut dyn Trait`).
* `substring_enumerator`, `top_k_packet_finder`, `packet_enumerator`, `packet_slab_neighbour`,
  `packet_slab_undo_stack`, `memory_mapper`, `file_output`, `perplexity_encoder`: heap structures with
  run-time pointers, callbacks with `void *` data, `mmap`, file I/O, floating point.

## Prescribed interface (normalised)
* Rust `LZMAPacketType` (fieldless enum, discriminants 0–4 equal to the C `#define`s) is written
  as its `u8` discriminant in `struct LZMAPacket { packet_type: u8, dist: u32, len: u16 }` (the
  DSL has no enums); inputs are restricted to the enum range by `requires a.type <= 4`.
* Associated functions `LZMAPacket::cmp`, `PacketSlab::memory_usage` become free functions
  `cmp`, `memory_usage` (the C names stay the keys).
* `LZMAState<'a>` projected like the C struct (`data: &'a [u8]` and `probs` omitted);
  `dists: [u32; 4]` written as a 4-element `Vec<u32>` (`VecView(lzma_state.dists, 4)`).

## Idioms
Struct constructors returned by value (designated initialisers) → Rust struct literal over
`Return.field`; field rename `type` → `packet_type`; `unsigned len` truncated into `uint16_t`
(C behaviour carried by `Return.len`); state machine on an in/out struct (`Post(...)`);
`assert(...)` turned into `requires` (`packet_type` in 1..4, `dist_index < 4`).

## Reference contracts (N = 4: the `dists[4]` array needs 4 elements)
45 obligations, all valid; 9 functions **certified**.

## Faults
| fault | verdict |
|---|---|
| `cmp`: `b.dist` taken from `a` | rejected by B |
| `push_distance`: result keeps 3 of the 4 distances | rejected by D |
| `update_ctx_state`: `ctx_state` from the pre-state | rejected by D |
| `long_rep_packet`: type reported as MATCH (2) | accepted (the C result type is the constant 4: no information lost; intent gap) |

## Findings
* Prescribed interface adequate for the sliced functions, modulo the enum normalisation.
  The Rust enum makes the type range 0..4 an invariant; the C `uint8_t type` field admits 5..255
  (handled here by `requires`).
* With `NDEBUG` the C `default: assert(false)` in `lzma_state_update_ctx_state` leaves the state
  unchanged for `INVALID`; the front end treats `assert` as a no-op, so the contract excludes it.
* Tool gaps: `VecView`/`Slice` over struct regions (2 functions); 2-D array struct fields;
  function-pointer struct fields / `dyn Trait` (≈30 functions).

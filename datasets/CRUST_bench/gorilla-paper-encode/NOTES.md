# gorilla-paper-encode (CRUST-bench) — Gorilla float compression: bit helpers and bit reader

Source: CBench/gorilla-paper-encode/gorilla.{h,c} (22 functions); prescribed interface:
RBench/gorilla_paper_encode/src/interfaces/gorilla.rs.

## Slice (`slice/gorilla_slice.c`, verbatim + `//@ requires`)
`bitslen`, `leading_zero64` (calls `bitslen`), `trailing_zero64` (de Bruijn table), and the bit
reader `bit_readbuf`, `read_bits` (calls `bit_readbuf` up to twice), `read_bit` (calls
`read_bits`), `can_read_bitfast`, `read_bitfast` — 8 functions; the typedefs, `de_bruijn64`, the
two `const static u8` tables and `bitreader_t` are copied. No data-flow edges between entry points.

| C | Rust (prescribed) | mapping |
|---|---|---|
| `u64` (`unsigned long`), `int` | `U64 = u64`, `i32` | identity |
| `bitreader_t *br` (`u8 *data; u32 len; u64 v; u32 n;`) | `&mut self` of `BitReader<'a> { data: &'a [u8], len, v, n }` (free function, self named `br`) | `BitReader { data: Slice((*br).data, (*br).len), len, v, n }`, post `Post(...)` of the same (the advanced `data` pointer and the decremented `len` are read in the post-state) |
| `bool` result | `bool` | `Return != 0` |

## Excluded
* `bitwriter_t` and its functions (`bitwriter_init`, `append_to_cache`, `write_bit`, `write_byte`,
  `write_bits`, `write_flush`): the struct holds an inline `u8 cache[1024]` (the front end models an
  array field as a pointer field, and Rust's `[U8; 1024]` has no DSL type; 1024 cells are far
  beyond the bound N); `memset(w, 0, sizeof(*w))` on the whole struct.
* `float_encoder_init`, `float_encode_write`, `float_encode_flush`, `float_cache_print`,
  `float_decode_block`, `float_decode_setbytes`, `read_next`: `f64` arguments/results, type punning
  `*(u64*)&v` / `*(f64*)&s->val`, structs embedding `bitwriter_t` / a 1024-byte array, `printf`.
* `bitread_reset`: re-points `br->data` to a *different* block (the `data` argument); an input's
  pointer field may not be pointed to another block (front-end restriction).

## Reference contracts (N = 4)
40 obligations: 37 valid, **3 counterexamples** (7 s). Certified: `bitslen`, `leading_zero64`,
`trailing_zero64`, `can_read_bitfast`, `read_bitfast`; **falsified**: `bit_readbuf`, `read_bits`,
`read_bit` (one root cause, below).

## Faults (`reference/faults.json`; verdicts counted on findings not already failing in the reference)
| fault | verdict |
|---|---|
| bitslen: `Return + 1` | accepted (information-preserving) |
| leading_zero64: input narrowed to 32 bits | **rejected B** |
| trailing_zero64: sentinel 64 reported as 0 | **rejected D** (u = 0 and u = 7 both give 0) |
| trailing_zero64 declares `-> u8` | **rejected A** (prescribed signature) |
| read_bitfast: post-state from `Pre` | **rejected A** |
| can_read_bitfast: `n > 0` instead of `n > 1` | accepted (the reader's `n` is in β, so the boolean is recomputable: intent gap) |

## Findings
* **C bug (check A, confirmed natively with ASan)**: `bit_readbuf` clamps the refill with
  `if (br->len && byte_n > br->len)`, so when the stream is exhausted (`len == 0`) the clamp is
  skipped, `byte_n == 8`, and it reads `data[0..7]` past the end and sets `len = 0 - 8` (wraps to
  4294967288). Witness: `len = 0, n = 0` (`bit_readbuf`), `len = 0, n = 64, nbits = 64`
  (`read_bits` refills after consuming 64 bits), `len = 0, n = 1` (`read_bit`). A native run of
  `read_bit` on a 3-byte heap buffer with `len = 0` gives `heap-buffer-overflow ... in bit_readbuf`.
  In the program the reader runs over the zero-padded 1024-byte `float_decoder_t.b`, which masks
  the over-read unless the block is ~1 KiB long (then it reads past `b` into the struct's
  `first`/`finished`/`err` fields). With `requires (*br).len >= 1` the `bit_readbuf` contract
  is validated (checked in a scratch copy), so the contract is otherwise right. Under the
  prescribed `data: &'a [u8]` a Rust port would panic here: the RBench interface cannot express
  "zero padding past `len`" — the C relies on readable bytes beyond the slice.
* `read_bits` returns `~0` both as the "no bits" sentinel and as a legitimate 64-bit value; the
  prescribed `-> U64` keeps the ambiguity (callers in `read_next` compare against `~0`).
* `read_bit` / `read_next`: `v = read_bit(&s->br) == ~0` assigns the comparison (precedence bug in
  `read_next`, outside the slice); noted, not checked.
* Tool gaps: the native replay harness fails on structs with pointer fields
  (`AttributeError: 'CPtr' object has no attribute 'signed'`), so the three counterexamples are
  "not replayed" by the tool (confirmed by hand instead); the printer shows `u64` parameters as
  `usize` in the prescribed-signature message.

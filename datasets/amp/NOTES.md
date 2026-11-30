# amp (CRUST-bench) — Abstract Message Protocol codec; only the u32 big-endian helpers are in scope

Source: `CBench/amp/src/amp.c` (`c/`); prescribed interface: `RBench/amp/src/interfaces/amp.rs` (`rust_interface/`).

**Slice** (`slice/amp_slice.c`, verbatim + `//@ requires`): `read_u32_be`, `write_u32_be` (2 of 5 C functions),
plus an **added client** `roundtrip` (write then read one length field; it stands for `amp_encode` followed by
`amp_decode_arg`; not migrated, only gives D a call site).

**Excluded** (all three public functions — every RBench item is out of scope):
* `amp_decode(amp_t *msg, char *buf)`: stores `buf + 1` into `msg->buf` (retargets an input struct's pointer
  field to another block: unsupported); Rust `Amp::decode(&mut self, buf: &str)` with `buf: String` field.
* `amp_decode_arg`: `malloc(len)` + `memcpy` from a cursor inside the message, advances `msg->buf`; Rust returns
  `&str`.
* `amp_encode(char **argv, int argc)`: pointer to pointers, `strlen`, VLA `size_t lens[argc]`; Rust
  `amp_encode(argv: &[&str]) -> String`.

**Prescribed interface**: none for the slice (`read_u32_be` / `write_u32_be` are `static` helpers without an RBench
counterpart; `fixed_interfaces` is empty). Chosen: `fn read_u32_be(buf: &[u8]) -> u32`,
`fn write_u32_be(buf: &mut [i8], n: u32)` (the DSL cannot cast a `SliceMut` over `char` to `&mut [u8]`, so the
out-buffer stays `&mut [i8]`).

## Reference contracts (N = 4)
9 obligations: 8 valid, 1 counterexample (1 s).
`write_u32_be` **validated**. `read_u32_be` **falsified** by A on its partial-specification obligation
`Pre(buf[0..3]) == 0 => Return <= 255` ("Read u32be": a length whose three high bytes are zero is that byte):
**C bug**, natively confirmed — `buf = {0, 0, 0, 0xFB}` returns `4294967291` instead of `251`. `char` is signed, so
`n |= buf[3]` sign-extends every byte ≥ 0x80 into the upper bits (and `buf[0] << 24` shifts a negative value, UB
that the interpreter does not model). In `amp_decode_arg` this turns any argument length with a byte ≥ 0x80 into a
huge `malloc` + `memcpy` (over-read of the message). Without the spec obligation the contract is **certified**
(`beta = Return` is realizable — the bug is invisible to checks B/D, it needs an intent statement).

## Faults
| fault | verdict |
|---|---|
| `read_u32_be` passes only 3 bytes (spec obligation omitted so B is reached) | rejected by B |
| `write_u32_be` post-state from `Pre` | rejected by A |
| `write_u32_be` length narrowed to `u16` | rejected by B |

(Faults 1–2 also repeat the reference's A counterexample on `read_u32_be`.)

## Findings
* **C bug**: signed-`char` sign extension in `read_u32_be` (above). The Rust port with `&[u8]` would silently fix it,
  so migrated tests generated from the C would disagree with a correct Rust implementation.
* **Interface**: RBench models the binary protocol with `&str` / `String` (`Amp.buf: String`, `decode_arg -> &str`):
  arbitrary binary payloads (non-UTF-8 bytes, embedded NULs) are not representable; `decode_arg` returning `&str`
  borrowed from `self` cannot also advance `self` without copying.
* Tool gaps: strings / `char **`, pointer-field retargeting, VLAs; `SliceMut(..) as &mut [u8]` not accepted.

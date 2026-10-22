# CRUST-bench dataset entries for stage-1 interface validation

Ten projects from CRUST-bench (`CBench` C sources, `RBench` hand-written Rust interfaces).
For each, an in-scope slice of the C code, the RBench signatures as **prescribed
interfaces** (`fixed_interfaces` in `migration.json`), a contract scheme written by an LLM
agent (Claude) mapping every sliced C function onto its RBench signature
(`reference/contracts.json`), realistic wrong mappings (`reference/faults.json`) and
`NOTES.md` (slice, excluded items with reasons, idioms, findings).

Validate one entry: `python3 -m semadapt check datasets/<name>` after `migrate`, or see the
script pattern in `NOTES.md`. Results below: 30 s budget per obligation, N as in each
`migration.json`; verdicts are counterexample / valid / timeout / unsupported.

## Reference contracts

| entry | sliced functions | edges | obligations | statuses | notes |
|---|---|---|---|---|---|
| morton | 3 | 0 | 14 valid | 3 certified | RBench interface **incomplete**: public `unmorton` has no Rust counterpart; a one-`u32` mapping for it is rejected by D |
| NandC | 10 | 13 | 87 valid | 10 certified | gate library, `bool*` out-parameters, call depth 4 (address-of locals now supported) |
| FastHamming | 5 | 0 | 16 valid, **1 counterexample** | 1 falsified, 3 validated, 1 certified | A: the domain of `hecc_decode_impl` admits a C **out-of-bounds read** of `outbuf` (also confirmed natively with ASan); fix needs a 16-byte buffer |
| libutf | 16 | 0 | 64 valid | 16 validated | UTF length/validate/convert; binary literals |
| murmurhash_c | 1 | 0 | 1 valid, 3 **unsupported** | inconclusive | key read as `uint32_t` chunks (type punning) — out of the modelled subset |
| c-aces | 6 | 1 | 26 valid, 3 **timeout** | 3 certified, 2 validated, 1 inconclusive | `xgcd` (64-bit `/`, `%` in a loop) undecided within 30 s |
| totp | 4 | 0 | 16 valid | 3 validated, 1 certified | byte packing/unpacking, rotations |
| gfc | 2 | 0 | 8 valid | 2 validated | Speck key schedule + encryption, 27 rounds (~41 s) |
| utf8 | 2 | 0 | 8 valid | 1 validated, 1 certified | C `const char*` mapped with `Slice(..) as &[u8]`; agent's own precondition bug (`offset` wrap) caught by A during authoring |
| libbase122 | 2 | 0 | 8 valid | 2 validated | non-`const` table that is never written is treated as a constant |

## Wrong mappings (`reference/faults.json`, normalised onto the current references)

| entry | verdict | fault |
|---|---|---|
| morton | REJECTED D | unmorton returns only the high half (fn unmorton(z: u64) -> u32, beta = Return.hi) — the RBench |
| morton | accepted | unmorton swaps lo and hi in the Rust struct |
| morton | accepted | morton passes the arguments in swapped order (alpha.hi = lo, alpha.lo = hi) |
| morton | REJECTED A | unmortoner narrows its result to u16 (beta = Return as u16, fn unmortoner(x: u64) -> u16) |
| morton | REJECTED A | unmortoner input narrowed to u32 (fn unmortoner(x: u32) -> u32, alpha.x = x as u32) |
| NandC | REJECTED B | add_bit: copy-paste slip, carry argument mapped from a (alpha.carry = a != 0) |
| NandC | REJECTED A | add_bit: carry_result expected value taken from the pre-state (Pre instead of Post) |
| NandC | accepted | not: result polarity inverted (beta.ret = Return == 0) |
| NandC | accepted | half_sub: operands swapped (alpha.a = b != 0, alpha.b = a != 0) |
| NandC | REJECTED B | xor: second operand dropped (alpha.b = a != 0) |
| FastHamming | accepted | hecc_encode: returned Vec forgets the trailing ECC byte (length insize instead of *outsize) |
| FastHamming | REJECTED D | hecc_decode: status mapping dropped (always Some) |
| FastHamming | REJECTED A | hecc_decode: decoded bytes read from the pre-state (Pre instead of Post) |
| FastHamming | REJECTED A | hecc_encode: input slice one byte short (Slice(inbuf, insize - 1)) |
| FastHamming | accepted | log2uint8: off by one (beta = Return + 1) |
| libutf | REJECTED A | utf8_length_from_latin1: slice one element short (Slice(data, len - 1)) |
| libutf | REJECTED A | latin1_convert_to_utf32: result slice expected from the pre-state (Pre instead of Post) |
| libutf | REJECTED A | utf32_convert_to_latin1: expected result only covers len - 1 units |
| libutf | accepted | utf32_validate: polarity inverted (beta = Return == 0) |
| libutf | REJECTED D | latin1_convert_to_utf8: result buffer sized len instead of 2*len |
| c-aces | undecided A,B,D | xgcd drops coefficient b (Xgcd.b := 0) |
| c-aces | undecided A,B,D | xgcd swaps coefficients a and b |
| c-aces | REJECTED A | are_coprime returns the C int unchanged (bool expected) |
| c-aces | accepted | clamp swaps min_value and max_value in alpha |
| c-aces | accepted | gcd forgets the coprime-style truth mapping: are_coprime polarity flipped |
| totp | REJECTED A | unpack32 expected post-state uses Pre instead of Post |
| totp | REJECTED D | unpack64 maps only the first 4 bytes of the 8-byte buffer |
| totp | REJECTED B | pack32 reads only 3 bytes (off by one) |
| totp | REJECTED A | rotl declares n as u32 instead of the prescribed i32 |
| gfc | accepted | speck_expand maps only 26 round keys (off by one) |
| gfc | REJECTED B | speck_encrypt passes only the 4-word master key instead of the 27 round keys |
| gfc | REJECTED A | speck_encrypt expected ciphertext uses Pre(ct) instead of Post(ct) |
| utf8 | REJECTED D | next_offset reported as the input offset (advance dropped) [on the &[i8] variant] |
| utf8 | REJECTED B | only the lead byte is passed to Rust (Slice(str, offset + 1)) [on the &[i8] variant] |
| utf8 | accepted | validity polarity flipped [on the &[i8] variant] |
| libbase122 | accepted | is_illegal polarity flipped |
| libbase122 | accepted | get_illegal_index precondition dropped (C asserts on legal bytes) |
| libbase122 | accepted | get_illegal_index result off by one (1-based index) |
| libbase122 | REJECTED A | is_illegal returns the C int (bool expected) |

Totals: **23 rejected, 2 undecided (solver timeouts), 14 accepted**.

Every accepted fault is an information-preserving reinterpretation — swapped fields or
arguments, inverted boolean polarity, an off-by-one in a *result* (`Return + 1`), an ECC
byte that is derivable from the data — except libbase122's "precondition dropped", which
is accepted because the C front end treats `assert` as a no-op (a modelling gap: a failing
C `assert` should count as an error). Information-preserving faults are the known intent
gap of the method (`docs/interface_validation.md` §8).

## Not chosen / excluded (details in each `NOTES.md`)

Projects in the pool that need features outside the modelled subset: Rust enums
(Holdem-Odds — whose RBench `HandType` also orders `Straight < Wheel`, the reverse of C;
libtinyfseq), run-time pointers inside structs / `malloc` (bitset, roaring-bitmap,
inversion_list, CircularBuffer, libqueue, rect_pack_h), mutable globals (Phills_DHT),
floating point (avalanche, satc, geofence), strings and time (ulidgen, leftpad).

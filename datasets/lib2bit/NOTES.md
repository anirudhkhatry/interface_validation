# lib2bit (CRUST-bench) — .2bit genome file reader; only the base-decoding helpers are in scope

Source: `CBench/lib2bit/2bit.c` (`c/`); prescribed interface: `RBench/lib2bit/src/interfaces/twobit.rs`
(`rust_interface/`).

**Slice** (`slice/twobit_slice.c`, verbatim + `//@ requires`): `byte2base`, `bytes2bases` (calls `byte2base`),
`getByteMaskFromOffset` (3 of 24 C functions).

**Excluded**: every function taking a `TwoBit *` (`twobitRead/Seek/Tell`, `NMask`, `softMask`, `constructSequence`,
`twobitSequence`, `getMask`, `twobitBasesWorker`, `twobitBases`, `twobitChromLen`, `twobit*Read/Destroy`,
`twobitOpen/Close`): `FILE *` / `mmap` I/O, index tables `uint32_t **nBlockStart`, `char **chrom` names with
`strcmp`, `realloc`, `double` results (`twobitBases` with `fraction`).

**Prescribed interface** (normalised): Rust `char` is written `i8` (the DSL has no `char`; C returns `char`
'T'/'C'/'A'/'G'): `fn byte2base(byte: u8, offset: i32) -> i8`,
`fn bytes2bases(seq: &mut [i8], bytes: &mut [u8], sz: u32, offset: i32)`,
`fn getByteMaskFromOffset(offset: i32)` (unchanged — **returns nothing**).

**Idioms**: 2-bit packed bases → characters via a local table initialised from a string literal (`"TCAG"`);
out-array of `sz` characters; partial first/last byte handling.
`bytes2bases` domain: the C has no length for the packed input; it reads `ceil((offset + sz) / 4)` bytes (at
least one). The DSL has no division, so the Rust `bytes` slice is given length `sz` (≥ the bytes read for
`sz ≥ 1`) and the precondition requires `sz` readable bytes — a conservative domain, stated in `requires`.

## Reference contracts (N = 4)
17 obligations: 16 valid, 1 counterexample (27 s).
`byte2base` and `bytes2bases` **validated**; `getByteMaskFromOffset` **falsified** by D (natively confirmed:
offsets 0 and 1 return 15 and 7, but the prescribed `()` result merges them). This is the faithful mapping onto the
prescribed signature: the RBench interface **drops the return value** (`pub fn getByteMaskFromOffset(offset: i32)`).
With `-> u8` and `beta = Return` (checked in a scratch copy) it is certified.

## Faults
| fault | verdict |
|---|---|
| `bytes2bases`: `seq` one base short | rejected by D (last base not represented) |
| `bytes2bases`: bases from `Pre` instead of `Post` | rejected by A (post-state correspondence) |
| `bytes2bases`: starting `offset` dropped (`0`) | rejected by B |
| `byte2base`: base order reversed (`offset ↦ 3 - offset`) | **accepted** (a bijection on 0..3: intent gap) |

(Each fault run also repeats the reference's D failure on `getByteMaskFromOffset`.)

## Findings
* **Interface defect**: `getByteMaskFromOffset` returns `()` in RBench; the C result (15/7/3/1) is lost (D).
* **Interface**: `bytes2bases` takes `bytes: &mut [u8]` although the C never writes it (`Frame` obligation
  holds); `&[u8]` would do. `getMask` (excluded) reads `*maskIdx` as an *input* (in/out cursor, `-1` = start)
  but the Rust `getMask(&mut self, tid, start, end) -> (u32, u32, u32)` has no cursor input: the iteration state
  is lost (not checkable: `TwoBit` index tables are pointers to pointers).
* Tool gaps: `FILE *`/`mmap`, pointer-to-pointer tables, `double`; DSL has no `/` (slice lengths such as
  `ceil(n/4)` are not expressible); no `char` type.

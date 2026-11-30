# libvcd (CRUST-bench) — VCD file reader

Source: `c/vcd.c`, `c/vcd.h`; prescribed interface `rust_interface/vcd.rs`.

**Slice** (`slice/libvcd_slice.c`, verbatim + `//@ requires valid(string, 1)`):
`get_signal_index` (1 of 8 C functions).

**Excluded**
* `vcd_read_from_path`, `parse_instruction`, `parse_timestamp`, `parse_assignment`: `FILE *`,
  `fgetc` / `fscanf` / `sscanf`, `strcmp`, `strchr`, `strncpy`, string literals (I/O, strings).
* `vcd_get_signal_by_name` (`strcmp`, `&str` key, returns `&vcd->signals[i]`),
  `vcd_signal_get_value_at_timestamp` (returns a `char *` into the struct; Rust
  `Option<&[u8; 64]>`): `signal_t` holds `char name[32]` and `value_change_t
  value_changes[4096]` (each with `char value[64]`) — array fields of struct type inside a
  struct are rejected (`struct field of type value_change_t*`); `vcd_t` is ~8.4 MB.
* `new_vcd` (`calloc` of `vcd_t`, same struct problem).

**Prescribed interface** (normalised — a VARIANT): RBench `get_signal_index(s: &str) ->
Option<usize>`; `&str` is out of scope, so `s` is written `&[u8]` (`Slice(string, 1) as
&[u8]`: the C reads only the first byte). Everything else as prescribed.

**Idioms**: `int` with `-1` sentinel → `Option<usize>`; character arithmetic (`*string - '!'`).

## Reference contract (N = 2)
`beta_ret = If(Return >= 0, Some(Return as usize), None)`.
5 obligations: 4 valid, **1 counterexample (D, natively confirmed)** → falsified.

D: the C does not return only `-1` for an invalid id. For any first byte below `'!'`
(space, control characters) or ≥ 0x80 (`char` is signed: `0xE6 - 33 = -59`) it returns a
negative id other than `-1`; the native witness: first byte `"F"` (70) → `-1` and `0xE6` → `-59`, both
mapped to `None`. At the C function's own boundary those results are distinguishable, so
the `Option` merges observations. This is a real (benign) C quirk: the comment-less
contract "returns -1 if invalid" is not what the code does; the only caller,
`parse_assignment`, stores the result in a `size_t` and tests `index == -1 || index >=
signals_count`, which rejects every negative value.

**Client variant** (`variant_client/`: `client.c` reduces `parse_assignment` to that index
check, `assignment_index(signal_id, signals_count)`, as a non-migrated client;
`get_signal_index` is then not an entry point): 5 obligations valid, **certified** — the
`Option` mapping is adequate for the way the project uses the result.

## Faults (on the prescribed variant; replayed natively)
| fault | verdict |
|---|---|
| only `-1` treated as sentinel (other negatives → `Some(huge)`) | **accepted** (injective, so D cannot object; intent gap) — also accepted in the client variant |
| first byte not passed (`Slice(string, 0)`) | rejected by B (+ D) |
| `Option` polarity inverted (`Some` for invalid ids) | rejected by D (valid ids 5 and 31 both → `None`); rejected by D-cut in the client variant |

## Findings
* `get_signal_index` returns arbitrary negative values (not only `-1`) for bytes below
  `'!'` or ≥ 0x80; benign for the in-project caller, observable at the function boundary
  (D counterexample, confirmed natively).
* `get_signal_index` returns ids up to 31 for bytes `'!'..'@'` but `parse_instruction`
  writes `vcd->signals[vcd->signals_count]` with no bound check (overflow after 32 `$var`s) —
  outside the slice (I/O).
* RBench `parse_timestamp(file) -> Result<Timestamp, _>` etc. take `&File`: out of scope.
* Tool gaps: `&str`, `char` arrays inside structs, `FILE *` I/O.

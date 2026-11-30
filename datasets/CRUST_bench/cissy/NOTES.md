# cissy (CRUST-bench) — CSV filter (fields, lines, column ranges) — NOTHING CHECKABLE

Source: `c/cissy.c`, `c/csvline.{c,h}`, `c/csvfield.{c,h}`, `c/range.{c,h}`; prescribed interface:
`rust_interface/{cissy,csvline,csvfield,range}.rs`.

**Slice**: none that the front end accepts (0 of 28 C functions). The attempt is kept in
`attempt/` (outside `reference/`): verbatim `csvline_getFieldCnt` and `rangeContainsNum` with their
structs, and probe contracts (`CsvLine` reduced to its integer fields).

| tried | result |
|---|---|
| `isBinChar(char c)` (a `switch` with GNU case ranges `case 1 ... 8:`) | **C parse error** for the whole file (pycparser has no case ranges); removed from the attempt. Rust side `is_bin_char(c: char)`: the DSL has no `char` type either |
| `csvline_getFieldCnt` (`return cline->currentIdx;`) | `unsupported: struct field of type void**` — `struct csvline` has a `struct csvfield** field` (pointer to pointer) and `char* eolStr` |
| `rangeContainsNum` (walks a linked list) | `unsupported: struct field of type void*` — `struct rangeElement* next`; Rust `&Option<Box<RangeElement>>` (a recursive type) is not expressible |

**Excluded (why)**
| construct | functions |
|---|---|
| NUL-terminated strings, `strlen`/`strncpy`/`strtok`, `getline`, `fprintf`, `FILE*` | `usage`, `debug` (variadic), `formatOutput` (`char**`), `outputLine`, `getField` (also mutable globals `gpQuoteIn`, `gpAllowBinaryFlag`, `gLineCnt`), `main`, `csvfield_set`, `csvfield_append`, `csvfield_printToFile`, `csvline_getField`, `csvline_printToFile`, `rangeElementToString`, `rangeListToString`, `parseIntRanges` |
| structs with pointer fields in memory (`char* data`, `struct csvfield** field`, `struct rangeElement* next`) | `csvfield_create`, `csvfield_reset`, `csvline_create`, `csvline_reset`, `csvline_getFieldCnt`, `csvline_addField`, `csvline_appendField`, `rangeCreate`, `rangeFree`, `rangeAdd*`, `rangeContainsNum` |
| Rust `String`, `Vec<CsvField>`, `Option<Box<RangeElement>>`, Rust enum `RangeType`, `char` | all prescribed signatures except `get_field_count` |

## Findings
- **C bug (natively confirmed)**: `csvfield_reset` does `pField->data = '\0';` — it sets the
  *pointer* to NULL (leaking the buffer) instead of writing a terminator (`pField->data[0] = '\0'`).
  `len` keeps the old capacity, so the next `csvfield_set` with a short field skips the
  re-allocation and `strncpy`s into NULL: ASan/UBSan on `create; set("abc"); reset; set("xy")`:
  "null pointer passed as argument 1 … SEGV" in `csvfield_set`. `csvline_reset` calls it for
  every field, so re-using a line after `csvline_reset` crashes. A Rust port behind
  `CsvField::reset(&mut self)` cannot reproduce this (`data: String`), so a test derived from the
  C would differ — the RBench interface silently assumes the intended behaviour.
- `rangeCreate` stores `-1` in `uint32_t start/end` (i.e. `u32::MAX`), and RBench's
  `RangeElement::new()` must reproduce that sentinel; `assert(num >= 0)` on a `uint32_t` is vacuous.
- Tool gaps: GNU case ranges (parse error for the whole translation unit), pointer fields in
  struct memory (`T**`, `T*` to structs, `char*`), strings, `char` / `String` / recursive `Option<Box<T>>`
  in the DSL.

## CBMC back end (wave 3)

### Slice / functions
`migration.json` sources: `slice/stdio_first.h` (only `#include <stdio.h>`: the CBMC harness includes the
sources in order and `csvfield.h` / `csvline.h` use `FILE` without including `<stdio.h>`), then the real
`c/csvfield.h`, `c/csvline.h`, `c/range.h`, `c/csvfield.c`, `c/csvline.c`, `c/range.c` unchanged.
`cissy.c` is not a source: pycparser (the project loader) rejects `isBinChar`'s GNU case ranges, and
`getField` reads the mutable globals `gpQuoteIn` / `gpDelimIn` that the Rust `get_field` does not take.
`"backend": "cbmc"`, `N = 3`. Selected: `csvfield_set`, `csvfield_append`, `csvfield_reset`,
`csvfield_create`, `csvline_getFieldCnt`, `csvline_create` (6 of 21 C functions in the three library files).

### Prescribed interface normalisations
* Methods as free functions, receiver = the C struct pointer (`&mut self` → `pField: &mut CsvField`,
  `&self` → `cline: &CsvLine`); `new()` → `fn new() -> CsvField` / `CsvLine`.
* `CsvField { data: String, len: usize }`: `data = CStr(pField.data)`, `len` = the C capacity field.
  `int bufStartIdx, int len` → `usize` (`requires >= 0`); `buf: &str = CStr(buf)`.
* **`CsvLine` normalised**: the prescribed `field: Vec<CsvField>` (C `struct csvfield **`, an array of
  pointers to structs) is dropped — the DSL has no map over an array of struct pointers;
  `CsvLine { fieldsize, current_idx, eol_str: CStr(eolStr) }`.
* Bounds: strings and blocks `<= 3` (`csvfield_append`: 2).

### Reference contracts (`reference/contracts.json`, 267 s)
Obligations: 17 valid, **2 counterexamples**, 1 timeout, 8 unsupported.
| function | A | B | D | status |
|---|---|---|---|---|
| `csvfield_set` | valid (bounded) | valid (bounded) | unsupported | inconclusive |
| `csvfield_append` | valid (bounded) | timeout (CBMC out of memory at 6 GB, two copies of `strlen`/`strncpy` over symbolic offsets) | unsupported | inconclusive |
| `csvfield_reset` | **counterexample** | – | unsupported | **falsified** |
| `csvfield_create` | valid (bounded, see below) | **counterexample** | unsupported | **falsified** |
| `csvline_getFieldCnt` | unsupported | unsupported | unsupported | inconclusive |
| `csvline_create` | valid | valid | unsupported | inconclusive |

D (observational adequacy) is unsupported on CBMC for every function here: observations of struct pointers
with pointer fields (`pField`) and pointer results ("pointers compare only within one run"), so no function
can reach validated.

* `csvfield_reset` — A: "CStr(pField.data) must be a NUL-terminated string in a valid region": the C sets the
  *pointer* `data` to NULL (`pField->data = '\0';`) instead of writing a terminator. **Confirmed natively**
  (gcc ASan/UBSan: `create; set("abc"); reset; strlen(data)` → null pointer argument, SEGV).
* `csvfield_create` — B: "the target function cannot exist": the 10-byte `data` buffer is `malloc`ed and never
  initialised, so `CsvField::new()`'s `data` depends on garbage. With `"cbmc": {"unwind": 12}` A also refutes
  it directly (`CStr(Return.data)` finds no NUL inside the 10 bytes); at the default unwind (`N + 3`) the
  `strlen` loop is cut and A is only a bounded pass. **Confirmed natively**: ASan (malloc fill `0xbe`)
  reports heap-buffer-overflow in `strlen` on a fresh field. Unwind 12 is not kept because it makes
  `csvfield_append`'s A run out of memory as well.
* `csvline_getFieldCnt` — "CBMC harness: struct field x.cline[0].field of type struct csvfield**".

### Faults (`reference/faults.json`, each = the full reference with one function changed)
| fault | verdict |
|---|---|
| `set`: `buf_start_idx` dropped (`0`) | rejected by B |
| `set`: field data read as the whole capacity (`StrN(data, len)`) | rejected by B |
| `set`: Rust `buf` = only the copied bytes (`StrN(buf, buflen)`), offset kept | rejected by B |
| `csvline_create`: `fieldsize` taken from `currentIdx` | **accepted** (both 0 after `create`: same value) |

### Findings
* C bug, confirmed natively: `csvfield_reset` NULLs the data pointer (leak + later NULL `strncpy`).
* C bug, confirmed natively: `csvfield_create` returns an unterminated, uninitialised string buffer; a
  `printToFile` / `append` (`strlen(pField->data)`) on a fresh field reads past it. The prescribed
  `CsvField::new()` (presumably an empty `String`) is not what the C does.
* Interface: `CsvField.len` is a capacity in C; a Rust `String` carries its own capacity, so the prescribed
  `len` field mirrors an implementation detail (the contract keeps it as the C value).

### Remaining blockers
* `struct csvfield **` struct fields: no CBMC harness inputs (`csvline_getFieldCnt`, `csvline_getField`,
  `csvline_reset`, `csvline_addField`, `csvline_appendField`, `csvline_printToFile`) and no map over an
  array of struct pointers in the DSL (`field: Vec<CsvField>`).
* Recursive Rust type `RangeElement.next: Option<Box<RangeElement>>` cannot be declared; linked-list harness
  inputs (`rangeContainsNum`, `rangeAdd*`, `rangeFree`, `rangeElementToString`, `rangeListToString`,
  `parseIntRanges`).
* D-entry on CBMC: observations of structs with pointer fields / pointer results unsupported.
* `cissy.c`: GNU case ranges (project loader), mutable globals in `getField`, `FILE *`, `main`.

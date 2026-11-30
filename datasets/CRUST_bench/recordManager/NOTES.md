# recordManager (CRUST-bench) — record/buffer/storage manager (out of scope)

Source: `CBench/recordManager/*.{c,h}` (copied to `c/`); prescribed interface:
`RBench/recordManager/src/interfaces/*.rs` (copied to `rust_interface/`). ~75 C functions (excluding tests).

**Nothing in scope; no slice.** The blocking constructs, by module:

| module | functions | blocking constructs |
|---|---|---|
| `storage_mgr.c` | 15 | file I/O (`fopen`, `fseek`, ...), `char *fileName`, `SM_FileHandle` has `void *mgmtInfo`; Rust `RC` enum results |
| `buffer_mgr.c` | ~15 | `BM_BufferPool` has `void *mgmtData` (cast to `Bufferpool *`) and `char *pageFile`; `printf`; mutable global `pageFound`; Rust `RC` enum |
| `record_mgr.c` | ~25 | `Schema` has `char **attrNames` (probe of `getAttrPos`: `unsupported: struct field of type char**`), `Record` has `char *data` (Rust `String`), `Value` is a union; `Record **` out-parameters |
| `expr.c` | 8 | `Value` union (int / `char*` / float / bool), `strcmp`, `Value **` |
| `rm_serializer.c` | 8 | `VarString` string building (`realloc`, `sprintf`, variadic macros), strings |
| `dberror.c`, `buffer_mgr_stat.c` | 7 | strings, I/O |

The integer-returning candidates are all blocked: `getRecordSize`, `getAttrPos`, `attrOffset` (Schema with
`char **`; Rust `Schema` has `Vec<String>` and `Vec<DataType>` with an enum `DataType`; `attrOffset` returns the
`RC` enum), `getNumReadIO`/`getNumWriteIO`/`getNumTuples` (`void *mgmtData`; Rust `Option<Box<dyn Any>>`),
`getBlockPos` (declared, never defined in the C).

Prescribed interface: return codes are a Rust `enum RC` (C `typedef int RC` + `#define`s); the DSL has no enums.

## Findings (by reading, not checked)
* C bug: `valueSmaller` has no `break` after `case DT_BOOL`, so a bool comparison falls through to `DT_STRING` and
  calls `strcmp` on `v.stringV`, i.e. on the bool's bits reinterpreted as a pointer (crash / UB).
* C bug: `boolAnd`/`boolOr` never set `result->dt = DT_BOOL` (unlike `boolNot`), so the result's type tag is
  whatever the caller left there.
* C: `getAttrPos`/`attrOffset` do not bound `attrNum` by `schema->numAttr` (out-of-bounds read of `dataTypes` for a
  bad index); `getAttrPos` indexes `sizes[]` by the enum value without checking it is in 0..3.
* Interface: `shift_updated_order(start, end, bm: &mut BM_BufferPool, page_num)` takes the public pool, while the C
  `ShiftUpdatedOrder` takes the private `Bufferpool *`; in Rust the private pool sits behind
  `Option<Box<dyn Any>>` and must be downcast — the prescribed interface hides the type the function works on.
* Tool gaps: Rust enums (RC on ~50 functions), strings, unions, `void *` struct fields, pointers to pointers,
  file I/O, floats.

## CBMC back end (wave 3)

### Slice / functions
No slice: `migration.json` lists the real `c/dt.h`, `c/dberror.h`, `c/dberror.c`, `c/storage_mgr.h`,
`c/storage_mgr.c` (`"backend": "cbmc"`, `N = 3`, `"cbmc": {"unwind": 40}`). Selected (3 of ~92 C
functions), all entry points observing `ret`: `errorMessage`, `printError`, `initStorageManager`.

Why nothing else (checked with cfront on the module files):
| module | status on the CBMC back end |
|---|---|
| `record_mgr.c` (getRecordSize, createSchema, getAttr, …) | cfront parse error (`record_mgr.h` → `expr.h`/`buffer_mgr.h` order), and CBMC rejects the file: **GNU nested functions** (`readIntFromHeader`, `allocateArray` inside `openTable`, line 193); `Schema` needs `Vec<String>` from `char **attrNames` (no per-element `CStr` term) and `Vec<DataType>` |
| `expr.c` (valueEquals, valueSmaller, boolNot/And/Or, evalExpr) | `Value` = `{DataType dt; union {int; char *; float; bool} v}` → cfront rejects `float` (whole `Value` unsupported); Rust `ValueUnion` is an enum **with payloads** (not expressible) |
| `buffer_mgr.c`, `buffer_mgr_stat.c` | every function takes `BM_BufferPool`, whose `void *mgmtData` is Rust `Option<Box<dyn Any>>` (not expressible); `getFixCounts` etc. return the private `Bufferpool`'s arrays |
| `storage_mgr.c` | `SM_FileHandle.mgmtInfo` is `Option<Box<dyn Any>>`; file I/O (`fopen`, `fseek`, …); `SM_PageHandle` = `String` over a 4096-byte page |
| `rm_serializer.c` | `VarString` builders (`sprintf`, `realloc`), `Schema` / `Value` as above |

### Prescribed interface normalisations
* `typedef int RC` + `#define RC_*` → the Rust `enum RC` (28 explicit discriminants, W1-dsl fieldless enum)
  via `EnumOf(RC, error)`; `requires`: `error` is one of the 28 codes (other ints have no Rust value).
* `char *` result of `errorMessage` → `String` = `Post(CStr(Return))`.
* Function names: RBench snake_case (`error_message`, `print_error`, `init_storage_manager`).

### Reference contracts (statuses)
15 obligations: 12 valid, 3 unsupported, 0 counterexamples (20 s with faults).
| function | status | note |
|---|---|---|
| `printError` | certified | only `ret` (unit) is observed: the line printed to stdout is not an observation the tool supports, so this certifies little more than "no UB for every code" |
| `initStorageManager` | certified | sets the global `pageFile = NULL`; no parameters, unit result (trivial) |
| `errorMessage` | inconclusive | A, B: `sprintf` has no body in CBMC ("arbitrary result and no effect"); D: a `char *` result cannot be observed across two runs |

### Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| `printError` codes shifted by one (`EnumOf(RC, error + 1)`) | REJECTED A (not a discriminant) |
| `printError` domain not restricted to the codes | REJECTED A (`EnumOf` side condition) |
| `errorMessage` message read before the call (`Pre(CStr(Return))`) | undecided (A inconclusive: `sprintf`) |

2/3 rejected, 1 undecided.

### Findings
* **C bug, confirmed natively** (gcc ASan): `valueSmaller` has no `break` after `case DT_BOOL`, so a bool
  comparison falls through to `strcmp(left->v.stringV, right->v.stringV)` on the bool's bits — with
  `false` / `true` operands ASan reports a SEGV in `strcmp` on address 0. (Not reachable by the checker:
  `Value` is blocked, see above.)
* By reading (unchanged): `boolAnd` / `boolOr` do not set `result->dt`; `getAttrPos` / `attrOffset` do not
  bound `attrNum`.

### Remaining blockers
* GNU nested functions in `record_mgr.c` (CBMC front end); cfront `float` in `Value`'s union; payload
  enums (`ValueUnion`, `ExprUnion`); `Option<Box<dyn Any>>` struct fields; `Vec<String>` from `char **`;
  `sprintf` / file I/O without CBMC models; `char *` results as D observations.

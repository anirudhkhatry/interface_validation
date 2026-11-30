# mvptree (CRUST-bench) — multi-vantage-point tree: nothing in scope

Source: `CBench/mvptree/mvptree.{c,h}` (`c/`, ~33 functions); prescribed interface:
`RBench/mvptree/src/interfaces/mvptree.rs` (`rust_interface/`). No slice, no `migration.json`, no contracts.

**Excluded (all functions) — blocking constructs**
* **floating point everywhere**: distances are `float` (`CmpFunc` returns `float`, `MVPDP.path` is `float *`, nodes
  hold `float *M1, *M2, *d1, *d2`; `find_splits`, `find_distance_range_for_vp`, `mvptree_retrieve(..., float radius)`,
  `is_nan(float)`).
* **pointers to pointers**: `MVPDP **points`, `void **child_nodes`, `MVPDP ***sort_points(...)`, results
  `MVPDP **` from `mvptree_retrieve`.
* **unions** (`Node` is a `union` of internal/leaf node structs, discriminated by a `type` field) and enums
  (`MVPDataType`, `MVPError`, node type).
* **strings and I/O**: `char *id` in each datapoint, `mvp_errstr` returns string literals, `mvptree_write` /
  `mvptree_read` / `write_datapoint` / `read_datapoint` / `extend_mvpfile` use `open`/`mmap`/`write`, `mvptree_print`
  uses `FILE *`.
* `void *` datapoint payloads and free callbacks (`MVPFreeFunc`).
The only integer-only candidates (`create_leaf`, `create_internal`, `free_node`, `dp_alloc`, `dp_free`) allocate the
above structures and have no RBench counterpart with comparable types (RBench uses `Vec<f32>`, `Arc`, `String`).

**Prescribed interface**: `MVPTree::new(...)`, `add(&mut self, points: Vec<MVPDatapoint>)`,
`retrieve(&self, target: &MVPDatapoint, knearest: usize, radius: f32) -> Result<Vec<MVPDatapoint>, MVPError>`,
`write`/`print`/`mvptree_read` with `&str` / `dyn Write`, `MVPDatapoint::new(id: String, data: Vec<u8>, ...)`,
helper methods on `Vec<MVPDatapoint>` (`select_vantage_points`, `find_splits -> f32`, `sort_points`).

## Findings (by reading; not checkable)
* **Interface**: `select_vantage_points(&mut self, nb, sv1_pos: i32, sv2_pos: i32, dist)` takes the two vantage
  positions **by value**, while the C writes them through `int *sv1_pos, int *sv2_pos` (out-parameters): the selected
  positions are lost in the Rust signature. `find_splits` returns `f32` while the C returns an `int` status and
  writes the split values into `tree`'s arrays.
* Tool gaps: `float`, pointers to pointers, unions, enums as types, strings, file I/O, `mmap`.

## CBMC back end (wave 3)

Run: `SEMADAPT_CBMC_MEM_MB=6000 PYTHONPATH=. python3 eval/crust_status.py --jobs 1 --out /tmp/w3_7 datasets/mvptree` (5 s).

**Slice / functions.** No slice: `sources` = `slice/prelude.h` (only `#include <stdio.h>`: `c/mvptree.h` uses `FILE`
without including it, and the harness includes the header before `mvptree.c`), `c/mvptree.h`, `c/mvptree.c`;
`"backend": "cbmc"`, `N = 2`, `"cbmc": {"unwind": 50}` (strlen of the longest message). `"functions":
["mvp_errstr"]` — 1 of 27 C functions. Every other function is still rejected **before** CBMC: project loading
parses the sources with cfront, which marks 26 functions unsupported (`type float`, `type Union`), so floats and
unions never reach the CBMC back end even though W1-dsl / CBMC handle them.

**Prescribed interface normalisations**: `error_to_string(error: MVPError) -> &'static str` → `-> &str` (no
lifetimes); the C enum (26 values, same order as the RBench enum) → fieldless `enum MVPError { Success = 0, … }`,
`alpha.error = EnumOf(MVPError, err)`, `requires 0 <= err <= 25`; result `Post(CStr(Return))`.

**Reference contracts**: 3 findings — 2 valid, **1 counterexample**: `mvp_errstr` **falsified** by A: "C execution
is undefined (array 'error_msgs' upper bound in error_msgs[err], mvptree.c:70)" for `err = 25`.
With `requires err <= 24` (`reference/contracts_err24.json`) every finding passes and `mvp_errstr` is
**certified** (A, B; 11 s).

**Faults**: 2 / 3 rejected — discriminant off by one (`EnumOf(MVPError, err + 1)`): REJECTED A (no variant 26);
C enum passed as raw `int`: REJECTED A (type); enum order reversed (`EnumOf(MVPError, 25 - err)`): accepted
(a bijection: the known intent gap).

**Findings**
* **C bug (CBMC, confirmed natively with UBSan + ASan global-buffer-overflow)**: `error_msgs[]` has 25 strings
  but `MVPError` has 26 values: the message for `MVP_NOSPLITS` ("unable to calculate split points") is missing.
  `mvp_errstr(MVP_UNRECOGNIZED = 25)` reads past the table, and every code from `MVP_NOSPLITS` on gets the next
  code's message (`MVP_NOSPLITS` → "distance value either NaN or less than zero", `MVP_BADDISTVAL` → "could not
  open file", `MVP_FILENOTFOUND` → "unrecognized node"). A Rust `error_to_string` over the 26-variant enum must
  either restore the missing message or reproduce the shift; the checker sees only the out-of-bounds read (the
  shift is the C's value, which the contract takes as given).

**Remaining blockers**: cfront front-end gating of `float` and `union` types (26 functions, including the RBench
methods `select_vantage_points`, `find_splits`, `sort_points`, `find_distance_range_for_vp`, `retrieve`, `add`);
pointers to pointers (`MVPDP **`), `void *` payloads, `Vec<MVPDatapoint>` / `Arc` / `String` targets, file I/O and
`mmap` (`write`, `read`, `print`).

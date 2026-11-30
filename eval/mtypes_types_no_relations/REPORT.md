# Migration types with relations off: propose + 10 repair rounds, 100 projects

Checker: the type layer plus If-Let and Null-Live, relations off (the run used the switch `--no-relations`, since removed: today's checker has relations off always): any relation other than identity, `len_of` and parameter groups make a proposal invalid, and the propose prompt offers identity types only (a C (pointer, length) pair is a slice and a `usize`). gpt-6.1-sol, pinning on, all cores as feedback, repair history on (`--history`). Cost: $8.67.

![rounds](rounds_bar.png)

![compare](compare.png)

| round | projects | accepted | rejected | invalid | no proposal | accepted so far | relations on, earlier run (so far) | cores | cost |
|---|---|---|---|---|---|---|---|---|---|
| 1 (propose) | 100 | 64 | 26 | 10 | 0 | **64** | 63 | 269 | $3.87 |
| 2 (repair 1) | 36 | 23 | 12 | 0 | 1 | **87** | 81 | 126 | $1.75 |
| 3 (repair 2) | 13 | 2 | 9 | 1 | 1 | **89** | 90 | 34 | $0.74 |
| 4 (repair 3) | 11 | 4 | 5 | 1 | 1 | **93** | 90 | 14 | $0.66 |
| 5 (repair 4) | 7 | 2 | 4 | 0 | 1 | **95** | 93 | 12 | $0.47 |
| 6 (repair 5) | 5 | 1 | 3 | 0 | 1 | **96** | 96 | 4 | $0.36 |
| 7 (repair 6) | 4 | 1 | 2 | 0 | 1 | **97** | 97 | 13 | $0.25 |
| 8 (repair 7) | 3 | 0 | 2 | 0 | 1 | **97** | 97 | 2 | $0.17 |
| 9 (repair 8) | 3 | 1 | 1 | 0 | 1 | **98** | 97 | 4 | $0.16 |
| 10 (repair 9) | 2 | 0 | 1 | 0 | 1 | **98** | 97 | 8 | $0.12 |
| 11 (repair 10) | 2 | 0 | 1 | 0 | 1 | **98** | 99 | 4 | $0.12 |

**98/100 accepted** (the earlier run with relations on, otherwise the same: 99/100; its folder was removed, its counts are in the table). Every accepted proposal is checked in full: none has a relation, `len_of` or a parameter group, so no flow is skipped (with relations on, 7-8 of the 99 rested on relations nothing checks).

- Accepted only with relations on: dict, mvptree. Accepted only with relations off: bostree.
- **dict**: rejected (14-31 cores). Its allocator callbacks (`dict->alloc.malloc` / `free`) take and return one `void *` that is a `Dict`, a `DictElem`, a `Vec<DictList>` and a byte buffer at different calls: no one Rust fn type is all of them. With relations on it was accepted with 13 related slots (55 flows not checked). In the run, rounds 2-11 were `no proposal`: the LLM refused ("no consistent full proposal exists under the fixed-slot restrictions") and the loop re-sent the same prompt, which the cache answered with the same reply. semadapt/mtypes/c_to_rust/run.py now says why the last reply was not a proposal; dict rerun with that (rerun_dict/): still rejected after 11 rounds (14 conflicts).
- **mvptree**: rejected (4 cores in the last round): `sort_points`' `counts` (an `int **` it fills) gets types its callers' `binlengths` / `bin2lengths` do not match, and each repair moves the conflict. With relations on, `counts` had a relation (11 flows not checked).

## Interfaces

Every accepted proposal as a Rust crate, `<project>/interface/{Cargo.toml,src/lib.rs}` (struct mappings, every signature, `unimplemented!()` bodies; semadapt/mtypes/c_to_rust/build_interfaces.py), checked with `cargo check`: **98/98 compile** (2148 functions). 25 interfaces use types the proposal does not define (opaque stubs, listed in interfaces.json as `external`). Summary: interfaces.json.

## Files and commands

- `<project>/round<k>.{prompt,reply,report}.txt`, `round<k>.json` (proposal), `lowered.txt`; `state.json`, `summary.json`, `run.log`; `rerun_dict/` (dict with the no-proposal fix).
- The per-round `check.json` files are not committed (.gitignore); regenerate: `PYTHONPATH=. python3 -m semadapt.mtypes.c_to_rust.save_artifacts eval/mtypes_types_no_relations --jobs 40`.
- Run: `PYTHONHASHSEED=0 PYTHONPATH=. python3 -m semadapt.mtypes.c_to_rust.run --history --rounds 11 --jobs 40 --all --out eval/mtypes_types_no_relations`
- Interfaces: `PYTHONPATH=. python3 -m semadapt.mtypes.c_to_rust.build_interfaces eval/mtypes_types_no_relations --jobs 24`
- Plots: `python3 eval/mtypes_types_no_relations/plot_rounds_bar.py`, `python3 eval/mtypes_types_no_relations/plot_compare.py`

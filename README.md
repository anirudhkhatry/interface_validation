# Migration types: LLM-proposed C→Rust interfaces, checked by a type system

Before any Rust is written, an LLM proposes a Rust type for every C function, parameter, struct field and
relevant local (a **migration type**: C type ↦ Rust type, with a relation where the Rust value is not the
C value itself). A checker turns the C program into subtyping constraints between those types and asks
z3 whether they hold together. If not, the minimal unsat cores go back to the LLM, which repairs the
proposal; the loop repeats until the interfaces are consistent.

## The checker (`semadapt/mtypes`)

General modules in `semadapt/mtypes/`, the C→Rust ones in `semadapt/mtypes/c_to_rust/`:

| step | module |
|---|---|
| lower each C function to a small language; every parameter, result and relevant local is a slot | `ir.py`; `c_to_rust/lower.py` (C front end: `semadapt/cfront.py`) |
| typing rules: each statement becomes hard and soft constraints between slot types | `constraints.py`; `c_to_rust/rules.py`, `lifetimes.py`, `generics.py` |
| migration types and subtyping (C semantics, Rust types, their pairing) | `core.py`; `c_to_rust/csem.py`, `rtypes.py`, `pairing.py` |
| check with z3: SAT → accepted; UNSAT → minimal cores, one per independent conflict | `smt.py`; `c_to_rust/soft.py` |
| reports, repair prompts, structured records | `report.py`, `artifacts.py`; `c_to_rust/report.py` |

A slot's Rust value is its C value (identity): a proposal with a relation, a length absorbed into a
slice (`len_of`) or a parameter group is invalid, since nothing would check them; a C (pointer, length)
pair is a slice and a `usize`.

Besides the type rules, two Rust rules: **If-Let** (inside `if (p != NULL)`, a read of `p` is its `Some`
value, as `if let Some(p) = p`) and **Null-Live** (a NULL that no read sees constrains nothing, Rust's
deferred `let p;`).

    PYTHONPATH=. python3 -m semadapt.mtypes.c_to_rust check <project dir or .c> <proposal.json>

## The repair loop (`semadapt/mtypes/c_to_rust/run.py`)

    PYTHONPATH=. python3 -m semadapt.mtypes.c_to_rust.run --rounds 11 --projects <a,b,...> --history --jobs 40 \
        --out <run dir> [--cache-dir <dir>]

Round 1 proposes, later rounds repair from the checker's feedback (every core, the representation
groups, and with `--history` the earlier rounds); pinning keeps everything outside the conflicts fixed.
The key is read from `/nas/secrets.env` (`openai-key`). `semadapt/mtypes/c_to_rust/save_artifacts.py` re-checks a
finished run's proposals and writes each round's `check.json`.

## Results

`eval/mtypes_types_no_relations/`: 100 CRUST-bench projects with the checker's relations off (identity
types only: no relations, no `len_of`, no parameter groups), 98 accepted after
10 repair rounds, every accepted proposal checked in full (`REPORT.md`, `rounds_bar.png`, every round's
prompt, reply, proposal and report), and each accepted interface as a crate that compiles
(`<project>/interface/`, `interfaces.json`; `semadapt/mtypes/c_to_rust/build_interfaces.py`).

## Stage 2: counterfactual tests (`semadapt/counterfactual_tests/`)

Counterfactual tests from the accepted interfaces: C mutants, LLM-written C drivers that kill them,
boundary recording through the migration types, and transport of each recorded call into a Rust test.
The folder holds the code: the library (`mutants.py`, `record.py`, `transport.py`,
`crate.py`, `driver_llm.py`, `prompts/`), the C build and run (`cbuild.py`, from the mutation baseline's
`rmt/cbench.py`), the driver (`run.py`) and the funnel report (`report.py`). Its data, for the 90 projects the baseline
has mutants for, is under `datasets/`: `CRUST_bench_mutants/<project>/mutants.json` (every valid mutant:
metadata and diff) and `CRUST_bench/<project>/cbench/tree.json` (the C tree the patches apply to and
the build reads, at its CBench paths; the files come from the project's `c/` where identical and from
`cbench/vendor/` otherwise). `make_data.py` built them once from the baseline and CBench; nothing
outside the repository is read afterwards.

    PYTHONPATH=. python3 -m semadapt.counterfactual_tests.run --all --mutants 10 --attempts 3 \
        [--interfaces <run dir>] [--out <dir>] [--cache-dir <dir>] [--cache-only [--replay-normalized]]
    PYTHONPATH=. python3 -m semadapt.counterfactual_tests.report <out dir>

`--interfaces`: a run directory of `semadapt/mtypes/c_to_rust/run.py` (default `eval/mtypes_types_no_relations`;
`eval/mtypes_llm_v4` is the older v4 run the first stage-2 run used). `--out` defaults to
`eval/counterfactual_tests_runs/default` (run outputs are not committed). `--cache-only` never calls the
LLM (a cache miss stops its mutant and the run exits 1). Needs gcc, patch, cargo/rustc, and the OpenAI key
in `/nas/secrets.env` (`openai-key`) or `OPENAI_API_KEY`.

## Data and tests

`datasets/CRUST_bench/<project>/`: the CRUST-bench projects the loop reads (`datasets/CRUST_bench/README.md`).
`datasets/refactorbench_js/`: RefactorBench-JS (Chen 2026), 123 JavaScript/React decomposition fixtures
(`refactoring/data/<fixture>/`: `src/`, the target file, a hidden test suite), as used by the
relational-mutation-testing baseline (`run_additional_datasets.py --benchmark refactorbench_js`); copied
unchanged from CRUST-bench/datasets/refactor-bench (`datasets/refactorbench_js/README.md`). Tests:
`PYTHONPATH=. python3 -m pytest -q tests`.

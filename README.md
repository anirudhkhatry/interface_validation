# Migration types: LLM-proposed C→Rust interfaces, checked by a type system

Before any Rust is written, an LLM proposes a Rust type for every C function, parameter, struct field and
relevant local (a **migration type**: C type ↦ Rust type, with a relation where the Rust value is not the
C value itself). A checker turns the C program into subtyping constraints between those types and asks
z3 whether they hold together. If not, the minimal unsat cores go back to the LLM, which repairs the
proposal; the loop repeats until the interfaces are consistent.

## The checker (`semadapt/mtypes`)

| step | module |
|---|---|
| lower each C function to a small language; every parameter, result and relevant local is a slot | `lower.py` (C front end: `semadapt/cfront.py`) |
| typing rules: each statement becomes hard and soft constraints between slot types | `rules.py`, `lifetimes.py`, `generics.py` |
| migration types, subtyping, the relations the type layer reads | `core.py`, `relations.py` |
| check with z3: SAT → accepted; UNSAT → minimal cores, one per independent conflict | `smt.py` |
| reports, repair prompts, structured records | `report.py`, `artifacts.py` |

Besides the type rules, two Rust rules: **If-Let** (inside `if (p != NULL)`, a read of `p` is its `Some`
value, as `if let Some(p) = p`) and **Null-Live** (a NULL that no read sees constrains nothing, Rust's
deferred `let p;`).

    PYTHONPATH=. python3 -m semadapt.mtypes check <project dir or .c> <proposal.json>

## The repair loop (`eval/mtypes_llm/run.py`)

    PYTHONPATH=. python3 eval/mtypes_llm/run.py --rounds 11 --projects <a,b,...> --history --jobs 40 \
        --out <run dir> [--cache-dir <dir>]

Round 1 proposes, later rounds repair from the checker's feedback (every core, the representation
groups, and with `--history` the earlier rounds); pinning keeps everything outside the conflicts fixed.
The key is read from `/nas/secrets.env` (`openai-key`). `eval/mtypes_llm/save_artifacts.py` re-checks a
finished run's proposals and writes each round's `check.json`.

## Results

`eval/mtypes_types_null_rules_full/`: 100 CRUST-bench projects, 99 accepted after 10 repair rounds
(`REPORT.md`, `rounds_bar.png`, every round's prompt, reply, proposal and report).

## Stage 2 (`semadapt/cftests`)

Counterfactual tests from the accepted interfaces: C mutants, LLM-written C drivers that kill them,
boundary recording through the migration types, and transport of each recorded call into a Rust test.

## Data and tests

`datasets/<project>/`: the CRUST-bench projects the loop reads (`datasets/README.md`). Tests:
`PYTHONPATH=. python3 -m pytest -q tests`.

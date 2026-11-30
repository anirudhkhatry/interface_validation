"""Migration types: typed interfaces between a source program and its migration (docs/migration_types (1).pdf).

The general machinery, independent of the two languages:
  ir.py           the small language function bodies are lowered to
  constraints.py  slots, type references, constraints, proposals
  core.py         migration types, their meaning in z3, subtyping and counterexamples; `LANG`, the hooks
                  a language pair registers
  smt.py          the check: labelled facts, minimal unsat cores, every independent conflict
  report.py       the report and the repair feedback
  artifacts.py    the report as data (`check_record`) and the checker version

A language pair lives in a subpackage and registers its hooks on import: `c_to_rust` (C to Rust:
`from semadapt.mtypes.c_to_rust import load, lower_source, check_proposal`).
"""

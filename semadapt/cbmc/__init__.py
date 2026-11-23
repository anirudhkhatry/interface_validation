"""CBMC back end for the C side of the checks (docs/cbmc_backend_plan.md).

translate.py (DSL terms -> C), harness.py (C harnesses per obligation), runner.py (running CBMC),
trace.py (CBMC results -> concrete inputs), checks_cbmc.py (checks A and B as `checks.Finding`s).
Selected by `"backend": "cbmc"` in migration.json or `semadapt check --backend cbmc`.
"""

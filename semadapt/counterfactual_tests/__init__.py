"""Stage 2 of docs/migration_types (1).pdf: counterfactual tests for accepted migration-type
interfaces.

For a C mutant P′ of the program P, an LLM writes a C driver that calls the interface functions;
it is run on P and on P′ with every interface call recorded at the boundary (`record.py`). If the
recorded observations differ, the driver kills P′, and every call recorded on P is transported
through the migration types into a Rust test (`transport.py`): the inputs are the C inputs mapped
into Rust values and the expected values are P's results mapped the same way, so the oracle comes
from the C program, never from a guess. The tests compile against the interface crate
(`crate.py`). Mutants come from the relational-mutation-testing baseline (`mutants.py`), the C
build and run is `cbuild.py`, reading `datasets/CRUST_bench_mutants/<project>/` and
`datasets/CRUST_bench/<project>/cbench/` (made once by `make_data.py`). The driver is `run.py`, the funnel `report.py` (`python3 -m semadapt.counterfactual_tests.run|report`).
"""

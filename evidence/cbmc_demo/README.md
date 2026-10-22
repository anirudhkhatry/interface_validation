# CBMC feasibility checks (2026-10-21)

Run with CBMC 6.7.0. Backs the "Feasibility" slide in `docs/slides/index.html`.

| file | check | command | result |
|---|---|---|---|
| `greet_b.c` | check B for `greet` with plan `Person { age }` (self-composition, two copies) | `cbmc greet_b.c --trace` | FAILURE: two inputs with `age = 0` and different `name` |
| `bigint_edge.c` | A5 on `bigint_from_string → add` (MSB-first vs LSB-first rule), CRUST-bench's real `bigint.h`, strings of 1–3 digits | `cbmc bigint_edge.c --unwind 5 --unwinding-assertions --no-malloc-may-fail --trace` | FAILURE on `"903"` (0.6 s) |
| `bigint_edge.c` | the same edge with adapter `c = reverse` | `cbmc bigint_edge.c -DADAPTER_REVERSE --unwind 5 --unwinding-assertions --no-malloc-may-fail` | SUCCESS (0.6 s) |

`bigint_edge.c` includes `/nas/CRUST-bench-COLM/CRUST-bench/datasets/CBench/bigint/src/bigint.h` by absolute path.

**Modelling note:** without `--no-malloc-may-fail`, CBMC lets `malloc` return NULL. `bigint_from_string`
never checks for NULL, so the adapter run then "fails" on the out-of-memory path. Whether
out-of-memory belongs to the domain is a decision the plan must state.

# CRUST-bench projects

The 100 CRUST-bench projects (`CBench` C sources) that the migration-types repair loop reads
(`semadapt/mtypes/c_to_rust/run.py`, `semadapt.mtypes.load`). Each `datasets/CRUST_bench/<project>/` has what the pipeline uses:

- `c/`: the project's C sources and headers. With no `migration.json`, these are the checked sources;
  they are always given to the LLM as read-only context.
- `migration.json` (some projects): `"sources"`, the files the checker reads instead of `c/` (a slice of
  the code in `slice/`, or wrappers in `wrap/`, e.g. Phills_DHT's `wrap/dht_state.c`).
- `NOTES.md` (some projects): what the slice or wrapper keeps and why.

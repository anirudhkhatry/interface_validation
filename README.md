# semadapt: interface-first C→Rust migration

**Solve and validate the global representation problem before solving implementation
problems.** Instead of translating each C function independently, semadapt first fixes
a target interface and executable source→target mappings for every function, validates
them globally against the C alone (before any Rust exists), repairs them from
counterexamples, freezes them, and only then has an LLM implement each function under
its frozen contract. Tests are migrated mechanically through the mappings.

## Workflow

### The contract

For each C function `f_s`, propose a Rust signature `f_t` and two executable mappings:
`α` (C input → Rust input) and `β` (C result → Rust result). The function-level law is

```
f_t(α(x)) = β(x, f_s(x))        β may read the C pre-state, return value and post-state
```

It is the specification of the translated function and, once Rust exists, its test
oracle. Contracts are written in a typed mapping DSL, `M = (D, α, β)`:

```
D        = ValidRegion(a, n) && ValidRegion(pos, 1)
alpha.a  = Slice(a, n)                                  # C (a, n)  ->  Rust &[i32]
beta.ret = If(Return != 0, Some(Post(*pos)), None)      # C status + out-param -> Option<usize>
oblig      (Return == 0) => Frame(*pos)
```

### Phases

| phase | what happens | needs Rust? |
|---|---|---|
| 1. Propose | target signatures and α/β for every function, respecting prescribed interfaces | no |
| 2. Validate and repair | checks A–D on the C; counterexamples drive mapping repair until the checks pass; then freeze | no |
| 3. Implement | an LLM implements each function under its frozen contract; `rustc` | yes |
| 4. Migrate tests | mutation-derived C tests become `assert f_t(α(x)) == β(x, f_s(x))` mechanically | yes |
| 5. Integrate | compose functions through the validated interfaces, insert adapters, run end-to-end tests | yes |

### Source-only checks (phase 2)

All checks are two-copy queries over a symbolic C interpreter:

| check | obligation | a counterexample is |
|---|---|---|
| **A** well-formedness / call sites | mappings type-check; at each data-flow edge f→g, `c(β_f(v)) = α_g(v)` for some adapter `c` (or no adapter, if direct composition is required) | the edge and a source value |
| **B** realizability | `α(x₁) = α(x₂) ⇒ β(x₁, f(x₁)) = β(x₂, f(x₂))` | two inputs that collapse under α but need different outputs |
| **C** adapter existence | `β_f(v₁) = β_f(v₂) ⇒ α_g(v₁) = α_g(v₂)` on reachable producer outputs | two producer values the consumer must distinguish |
| **D** observational adequacy | `M(v₁) = M(v₂) ⇒ Obs(C[v₁]) = Obs(C[v₂])` for continuations to the entry points | two values merged by the mapping but distinguished by the program |

Mapping statuses: `proposed → falsified | validated` (survived bounded falsification)
`| certified` (finite domain fully explored, or exhaustive within the stated bounds).

### Repair loops

- **Interface loop** (phase 2): candidate mappings → checks → counterexamples → repair → revalidate.
- **Implementation loop** (phases 3–4): candidate Rust → migrated tests → repair the body.
- Escalate from the implementation loop to the interface loop only on evidence that a
  mapping itself is inadequate; never change a frozen interface silently.

## Repository layout

```
semadapt/            the tool (Python)
tests/               pytest suite (229 tests)
projects/            multi-function C projects with structs; the workflow's main fixtures
examples/            single-function C sources with migration.json, a Rust target and seeded bugs
benchmarks/          single-function C/Rust pairs with seeded Rust bugs
datasets/            10 CRUST-bench projects: sliced C, RBench interfaces as prescribed
                     interfaces, reference contracts, realistic wrong mappings (see datasets/README.md)
eval/                evaluation scripts and results (run_eval.py, oracle.py, results.md)
evidence/
  global_examples/   bigint, CircularBuffer, impcheck: why global consistency checks are
                     needed, with good/bad interfaces and adapters and CBMC checks on the real C
  cbmc_demo/         CBMC feasibility checks (check B on greet; bigint edge on real C)
  sactor_measure/    measured cross-function mismatches in SACTOR's released C→Rust outputs
llm.example.toml     LLM provider configuration template
TODO.md              progress by step
```

### Modules (`semadapt/`)

| phase | modules |
|---|---|
| project model and state | `project.py` (functions, call graph, data-flow edges, entry points, observations, prescribed interfaces), `state.py` (persistent, resumable migration state) |
| contract language | `dsl.py` (DSL + type checker), `syntax.py` (textual syntax LLMs read and write; round-trips) |
| 1–2 propose, validate, repair | `interface.py` (proposal → checks → repair → freeze), `checks.py` (checks A–D), `roles.py`, `space.py` (static roles, candidate mappings) |
| 3 implement | `implement.py` (batched LLM implementations → `rustc` → migrated tests → body repair) |
| 4 test migration | `mutants.py`, `counterfactual.py`, `wraps.py` (source mutants, contract counterfactuals, C wrap-around witnesses), `transport.py` (`assert f_t(α(x)) == β(x, f_s(x))`, native C oracle) |
| LLM access | `llm/` (provider-neutral; Anthropic Message Batches, OpenAI Batch, sync, recorded replay, fake) |
| core | `types.py`, `values.py`, `engine.py` (path exploration with state merging), `ranges.py`, `semantics.py`, `cfront.py` (C interpreter) |
| optional verification | `checker.py`, `rustfront.py` (bounded checking of a Rust implementation against a contract) |

## Running

```
python3 -m semadapt migrate projects/people     # interface loop, then implementation loop
python3 -m semadapt status  projects/people
python3 -m semadapt check   datasets/morton     # checks A–D on a migrated project
python3 -m pytest -q
```

LLM access: copy `llm.example.toml` to `llm.toml` and put `ANTHROPIC_API_KEY` /
`OPENAI_API_KEY` in `.env` (gitignored). The requests of a round are sent as one batch
job. Without a key, the offline `recorded` provider stops the run, writes the prompt to
`PROJECT/.migration/llm/prompts/<id>.txt`, and resumes once a response is placed in
`PROJECT/.migration/llm/manual/<id>.txt`.

## Status

Done: project model and state, C structs, checks A–D, LLM layer, interface loop,
implementation loop, mutation-guided test migration. Open (see `TODO.md`):

- a deterministic proposer for simple single-function cases;
- attributing test failures to callees rather than callers;
- synthesizing and inserting adapters on edges that need them (only direct edges are integrated today);
- fan-in coherence and call-sequence checks for long-lived state (motivated in `evidence/global_examples/`);
- evaluation on 3–6 C projects with structs against the research questions.

## Limitations

- Bounded checking (regions ≤ N elements, unrolled loops): passing is not a proof.
- C subset: integer scalars, structs of integers (by value or pointer), pointers to integer
  arrays (distinct, non-aliasing regions), `void*` contexts, pure callbacks. No pointers
  inside structs, no strings.
- Data-flow edges are found only for call results passed (directly or via a local) to calls.
- The Rust interpreter covers a subset; real execution of target code goes through `rustc`.

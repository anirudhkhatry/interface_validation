# What the current pipeline does

This describes the code as it is (`semadapt/`), not the full plan in `README.md`.
One command drives everything:

```
python3 -m semadapt migrate PROJECT_DIR [--reset] [--max-rounds K] [--check-timeout S]
python3 -m semadapt status  PROJECT_DIR      # print the saved state
python3 -m semadapt check   PROJECT_DIR      # re-run checks A–D on the current contracts
```

```
C project + migration.json
        │
        ▼
 ┌──────────────────── interface loop (interface.py) ────────────────────┐
 │ LLM proposes contracts ─► checks A–D on the C (checks.py)             │
 │        ▲                         │                                    │
 │        │ repair: record widening │ counterexamples?                   │
 │        │ (deterministic), else LLM ◄──── yes                          │
 │                                  │ no                                 │
 │                                  ▼                                    │
 │                           freeze contracts                            │
 └──────────────────────────────────┬────────────────────────────────────┘
                                    ▼
 ┌────────────────── implementation loop (implement.py) ─────────────────┐
 │ LLM implements every function (one batch) ─► assemble crate ─► rustc  │
 │        ▲                                                   │          │
 │        │ feedback: compiler errors / failing tests         ▼          │
 │        └──────── derive tests from C ─► migrate through α/β ─► run    │
 │  "CONTRACT_INADEQUATE" from the LLM ─► back to the interface loop     │
 └──────────────────────────────────┬────────────────────────────────────┘
                                    ▼
                     PROJECT_DIR/.migration/lib.rs
```

## 0. Input

A project directory with C sources and `migration.json` (`project.py`):

```json
{
  "name": "people",
  "entry_points": ["run"],
  "observations": {"run": ["ret", "greeting"]},
  "fixed_interfaces": {"run": "fn run(r: &Record) -> (bool, i32)"},
  "direct_composition": false,
  "N": 3
}
```

- `entry_points` / `observations`: what the outside world calls and sees (the return
  value, and the post-state of pointer parameters).
- `fixed_interfaces`: Rust signatures imposed from outside (e.g. CRUST-bench's RBench).
- `direct_composition`: if true, producer and consumer representations must agree with no adapter.
- `N`: the bound on array regions and loop unrolling used by every check.

`project.py` parses the C (pycparser) and builds the **call graph**, the **entry points**,
the **data-flow edges** and the **argument edges**. A data-flow edge `f → g.p` exists when
the result of a call to `f` is passed, directly or through a local assigned once from
that call, as argument `p` of a call to `g`. An argument edge `f.p → g.q` exists when `f`
passes its own pointer parameter `p` unchanged as `g`'s parameter `q`.

## 1. State

Everything is kept in `PROJECT_DIR/.migration/state.json` (`state.py`), so a run can stop
and resume at any point, in particular while waiting for an LLM batch:

- per function: the contract, the **mapping status** (`proposed → falsified |
  inconclusive | validated | certified`, then `frozen`), the implementation and the
  **implementation status** (`not_started | compiling | failing_tests | passing_tests`);
- edges, observations, counterexamples (obligation, inputs, affected mappings, repair
  status), pending LLM requests and a log.

A contract is `f_t(α(x)) = β(x, f_s(x))` under a precondition `D`, written in the textual
DSL (`syntax.py`, `dsl.py`). That textual form is what the LLM reads and writes:

```
target   : fn find_first(a: &[i32], target: i32) -> Option<usize>
requires : ValidRegion(a, n), ValidRegion(pos, 1)
alpha    : a = Slice(a, n), target = target
beta_ret : If(Return != 0, Some(Post(*pos)), None)
oblig    : Return == 0 => Frame(*pos)
```

## 2. Interface loop (`interface.py`)

1. **Propose.** If any function lacks a contract, one LLM request asks for contracts
   for the **whole project at once**: Rust struct types plus target signature, α, β,
   preconditions and obligations for every function, respecting `fixed_interfaces`. The
   answer is JSON in the DSL and is parsed and installed.
2. **Check.** `run_checks` evaluates checks A–D (below) on the C alone. Each obligation
   ends as *counterexample*, *valid* or *timeout* (30 s budget each, 20 s per solver query).
3. **No counterexamples →** every contract is **frozen** (timeouts are recorded as
   undecided) and the loop returns `frozen`.
4. **Counterexamples →** repair, then go back to step 2:
   - **Record widening (deterministic, tried first).** If the counterexample is two
     source structs that differ in some fields but were collapsed, those fields are added
     to every target struct built from that source struct, across all contracts.
   - **Otherwise an LLM repair request** with the failing findings and their
     counterexamples; the returned contracts replace the old ones.
5. Stops with `stuck` after `--max-rounds` (default 5), or `waiting` if an LLM answer is
   not available yet.

### Checks A–D (`checks.py`)

All are queries over one or two symbolic copies of the C program (`cfront.py` interpreter,
`engine.py` path exploration with state merging, z3):

| check | question | counterexample |
|---|---|---|
| **A** | Do the contracts parse and type-check against their signatures? Do α/β read only memory that `D` makes valid, and do the obligations (e.g. frame conditions) hold on every defined C execution? At each edge `f → g.p`, do the representations agree (identity), or is an adapter required (a failure if `direct_composition`)? When a caller passes its own pointer parameter to a callee whose Rust interface needs `&mut` but the caller holds it only as `&T` or by value, a copy is required (a failure if `direct_composition`) | a type error, a violated obligation, or an edge plus a source value |
| **B** realizability | `α(x₁) = α(x₂) ⇒ β(x₁, f(x₁)) = β(x₂, f(x₂))` | two C inputs with the same Rust input but different required Rust outputs |
| **C** adapter existence (edges needing an adapter) | `β_f(v₁) = β_f(v₂) ⇒ α_g(v₁) = α_g(v₂)` | two producer values the consumer must tell apart |
| **D** observational adequacy | *entry:* `β_E(x₁) = β_E(x₂) ⇒ Obs_E(x₁) = Obs_E(x₂)`; *cut:* for each call to `f` inside an entry point `E`, replace its transition (result and, for pointer parameters, the cells it writes) with another one `f` could make: `β_f` equal ⇒ `Obs_E` unchanged | two values the mapping merges that the program's observations distinguish |

Passing is `validated` (bounded). It is `certified` only when exploration was exhaustive:
loop-free code, no array-valued inputs, no path cut by the bound. Within a run, results are memoised
on the contracts they depend on, so a repair re-checks only what changed.

## 3. Implementation loop (`implement.py`)

Runs only on frozen contracts, which it never changes.

1. **Implement.** One LLM request per function that lacks a passing implementation,
   with the C source, the frozen signature, its contract, and its callees' signatures.
   All requests of a round go out as **one batch**.
2. **Escalate.** If an answer starts with `CONTRACT_INADEQUATE`, that function is
   unfrozen and the driver re-enters the interface loop.
3. **Assemble and compile.** The struct declarations and all functions, callees first,
   are concatenated into one `lib.rs` and compiled with `rustc`. Compiler errors are
   attributed to functions by line span and fed back to the LLM.
4. **Derive tests from the C**, up to 12 per function, deduplicated:
   - `wraps.py`: inputs where C's defined wrap-around happens (unsigned overflow,
     negative → unsigned), where a plain Rust `+` panics;
   - `mutants.py`: C AST mutants (operator swaps, ±1 constants, negated conditions,
     deleted statements); the solver finds an input where original and mutant differ;
   - `counterfactual.py`: small mutations of the contract itself (e.g. `Slice(a, n)` →
     `Slice(a, n-1)`); the solver finds an input where the intended and the mutated
     mapping predict different results.
5. **Migrate tests mechanically** (`transport.py`). For each input `x`, the Rust test is
   `assert f_t(α(x)) == β(x, f_s(x))`. The expected value comes from running the C, and no
   LLM touches a test. A native C harness can confirm the interpreter's expected values.
6. **Run** all tests with `rustc --test -C overflow-checks=on`. Failing tests (up to 3,
   with output) go back to that function's LLM request; passing functions are marked
   `passing_tests`.
7. Repeats up to 4 rounds. Returns `passing`, `waiting`, `escalate` or `stuck`.

When everything passes, the crate is written to `PROJECT_DIR/.migration/lib.rs`.

## 4. LLM access (`llm/`)

- Providers: Anthropic (Message Batches), OpenAI (Batch API), synchronous mode,
  `recorded` (replay of cached responses) and `fake` (tests). Configured in `llm.toml`;
  keys come from `.env`.
- Requests of one round are sent as one batch; responses are cached, so a long batch
  never loses work.
- **Offline (no key):** the run stops and writes the prompt to
  `.migration/llm/prompts/<id>.txt`; put an answer in `.migration/llm/manual/<id>.txt` and
  re-run `migrate` to resume. `projects/people/.migration/` keeps such a run.

## 5. What it does not do yet

- **No adapters are generated or inserted.** Check C decides whether an adapter can
  exist on an edge, but `assemble` only concatenates functions, so a project works end to
  end only when every edge composes directly.
- **Data-flow edges are syntactic.** Call results passed to calls and pointer parameters
  forwarded to callees are found; flows through out-parameters, struct fields stored and
  read later, client code, or the heap (e.g. a hash table) are not.
- **No fan-in coherence** across all producers of a type, and **no call-sequence checks**
  for long-lived object state (see `evidence/global_examples/`).
- **No deterministic proposer.** The first proposal always comes from the LLM.
- **Test failures are not attributed to callees.** A caller is asked to repair even when
  only its callee is wrong.
- **Bounded:** passing a check is evidence, not proof, unless the status is `certified`.
- **C subset:** integer scalars, structs of integers (by value or pointer), integer arrays
  (distinct, non-aliasing regions), `void*` contexts, pure callbacks. No pointers inside
  structs, no strings.

## 6. Other entry points

- `semadapt check` re-runs checks A–D on saved contracts (used for `datasets/`, where the
  contracts were written ahead of time).
- `eval/run_eval.py` replays reference contracts and implementations on `projects/` and
  compares the test generators (`eval/results.md`).
- `checker.py` / `rustfront.py`: optional bounded verification of an existing Rust
  implementation against a contract. It is not part of `migrate`.

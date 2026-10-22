# Progress

Plan: see the Workflow section of `README.md`.

## Step 0 — cleanup
- [x] git snapshot of the first prototype (commit `3891067`)
- [x] remove post-hoc synthesis (`synth.py`), behaviour-only baseline, masking metadata, old eval, old CLI, `docs/scaling_plan.md`
- [x] validate the state-merging change: branches merged, loop exits forked; all 15 reference contracts verify up to N = 32
- [x] README / TODO rewritten

## Step 1 — project model and state
- [x] `project.py`: multi-function C project, call graph, data-flow edges, entry points, observation spec
- [x] `state.py`: persistent migration state (functions, edges, observations, counterexamples, statuses, pending LLM batches)
- [x] textual DSL syntax: `pretty` ⇄ `parse` round trip

## Step 2 — C structs  _(parallel agent, done)_
- [x] structs in `cfront` (by value / by pointer, field-sensitive memory)
- [x] `Field` over C structs in the DSL; Rust structs in `rustfront` and `transport`
- [x] merging soundness fix: a speculated branch that ends the path no longer drops the opposite world

## Step 3 — source-only checks
- [x] check A: well-formedness + call-site compatibility
- [x] check B: realizability (`α(x₁)=α(x₂) ⇒ β(x₁,f(x₁))=β(x₂,f(x₂))`)
- [x] check C: adapter existence on data-flow edges
- [x] check D: observational adequacy w.r.t. entry-point observations
- [x] demo: C `extract/eligible/greet` — the age-only mapping is rejected before any Rust exists

## Step 4 — LLM layer  _(parallel agent, done)_
- [x] config: provider (OpenAI / Claude), model, key env var, batch on/off
- [x] backends: Anthropic Message Batches, OpenAI Batch, synchronous, recorded/replay cache
- [x] resumable batch rounds stored in the migration state

## Step 5 — interface loop
- [x] LLM proposer → checks → counterexamples → repair (deterministic record widening, else LLM repair) → freeze
- [ ] deterministic proposer from `roles.py`/`space.py` (single-function, non-struct cases)

## Step 6 — implementation loop
- [x] LLM implements under the frozen contract (one batch per round) → `rustc` → migrated tests → body repair; `CONTRACT_INADEQUATE` escalation
- [x] `wraps.py`: tests where C's defined wrap-around happens (Rust debug panics there) — found a bug the other generators missed
- [ ] attribute test failures to callees (today a caller is also asked to repair when only its callee is wrong)

## Step 7 — mutation-guided test migration  _(parallel agent, done)_
- [x] C AST mutation operators; distinguishing inputs by source/source solving; mechanical migration

## Step 8 — integration and evaluation
- [x] worked example `projects/people` end to end (state + prompts + responses in `projects/people/.migration/`)
- [x] assemble crate; entry-point tests are migrated end-to-end tests (`run`)
- [ ] synthesize and insert adapters on edges whose requirement is `adapter` (today only direct edges are integrated)
- [ ] benchmark: 3–6 C projects with structs; evaluation of README-2's research questions

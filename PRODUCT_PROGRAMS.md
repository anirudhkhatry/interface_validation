# Product programs for unbounded interface and adapter verification

Scope: verifying **interfaces and adapters before any Rust exists**, i.e. the obligations
of checks A–D and of adapters on data-flow edges. Verifying Rust implementations
(Law_f, C × Rust) is out of scope here.

## 1. What the checks do today

Every check in `semadapt/checks.py` is a query over one or two **symbolic copies of the C
program**, built by **path enumeration** (`engine.explore`):

- Each copy's paths are enumerated separately. Loops are unrolled up to
  `loop_cap = N + 2` iterations; arrays have at most `N` elements (`N` is 2 in most projects).
  Paths that exceed the bound end as `bound` and are dropped.
- Two-copy checks (B, C, D) solve **every pair of paths**, one from each copy
  (`for p1 in paths: for p2 in paths: solve(...)`).
- A finding is `certified` only when exploration was **exhaustive**: no loops, no array
  inputs, no path cut by the bound. Everything else that passes is `validated` (bounded).

| layer | does it exist? |
|---|---|
| bounded counterexample search (two copies, path pairs) | **yes**, for A, B, C, D |
| reasoning about mappings for *all* values (unbounded arrays) | no: mapping terms are evaluated on values of at most `N` elements |
| invariants of one program (what a producer can return, or a module invariant) | no: "reachable outputs" means the outputs of bounded paths |
| relational invariants over two runs (a product program) | no: two independent runs are paired path by path; no alignment, no invariants |
| adapter verification | no: check C decides whether an adapter *exists*; no adapter is generated, inserted or verified |

So today's guarantees are: **counterexamples are real** (each comes from a complete,
in-bound path of the real C), and **passing means "no counterexample within N"**, except
for loop-free, array-free functions.

## 2. Which obligations actually need a product

Sort the obligations by what they quantify over:

| obligation | quantifies over | needs |
|---|---|---|
| adapter correctness `c(β_f(v)) = α_g(v)` | one value `v` | one run of the producer |
| A5 `β_f(v) = α_g(v)` | one value | one run |
| check C `β_f(v₁) = β_f(v₂) ⇒ α_g(v₁) = α_g(v₂)` | two outputs, **unrelated inputs** | two independent runs |
| fan-in (two producers `f₁`, `f₂` → one consumer) | two outputs of different functions | two independent runs |
| check B `α(x₁) = α(x₂) ⇒ β(x₁, f(x₁)) = β(x₂, f(x₂))` | two runs on **coupled inputs** | a **product** of `f` with itself |
| check D (entry, cut) | two runs of an entry point, coupled | a **product** of `E` with itself |

The first four constrain only **outputs**. Their two runs share nothing, so aligning them
gains nothing. What they need is a description of what the producer can return. Only
B and D couple the inputs of two runs of the same code, and only they need a product
program.

## 3. Three layers of unbounded verification

### Layer 1: mapping algebra (no program reasoning)

Many adapter and edge obligations hold for **every** value of the type, independent of the
program:

- bigint `reverse`: `out[i] = d[i]`, `in[i] = d[size−1−i]` ⇒ `reverse(out)[i] = in[i]` for all arrays;
- impcheck `push_zero`: holds for every clause.

These are SMT validity queries over the DSL terms, **unbounded** if the mappings are
written index-wise (`out[i] = …`, no loops in α, β or adapters). That puts them in a
decidable fragment of the array theory, which is a reason to keep the DSL that way.

### Layer 2: invariants of one program

When an obligation depends on which values are actually produced, prove a **unary
invariant** of the producer and use it as the domain of a layer-1 query:

- digits in 0..9; clause literals ≠ 0 (impcheck's drop-everywhere interface);
- **module invariants** for long-lived objects. CircularBuffer: "`data_size == 0` ⇒ empty;
  otherwise the offsets are C's", established by `new`/`reset` and preserved by
  `push`/`pop`/`read`. That covers **all call sequences**, replacing the bounded sequence check.

Tooling: constrained Horn clauses (CHCs) over the C interpreter's encoding, solved by
z3's Spacer (already a dependency through z3). Over-approximating the reachable set is
sound for proving: it can only add false alarms, never hide a counterexample.

### Layer 3: self-products, for B and D only

Run `f` with itself in **lockstep** (`while (c₁ ∧ c₂) { body₁; body₂ }`), with inputs coupled
by `α(x₁) = α(x₂)`. Encode as CHCs with an unknown relational invariant `Inv(loc, σ₁, σ₂)`
at each loop head, and let Spacer infer it.

- Where control flow depends only on what α keeps, the copies take the same branches and
  the invariants are equalities (`i₁ = i₂ ∧ acc₁ = acc₂`).
- Where lockstep breaks, erased data is steering control flow. That is exactly when B or D
  tends to fail, so the case goes to the bounded counterexample search.
- D-cut needs the two runs to call `f` on different arguments. Start with lockstep plus a
  sequential fallback, and use smarter alignment later.

## 4. What the product framing solves

| problem today | after |
|---|---|
| **Loops are unrolled**: any function with a loop is at best `validated` | invariants replace unrolling; a proof gives `certified` |
| **Arrays are capped at N** (usually 2) | index-wise mappings plus quantified invariants cover all sizes |
| **Counterexamples deeper than N are missed** | CHC solvers return counterexample traces of any depth |
| **Two-copy checks pair every path with every path** (quadratic, a source of timeouts) | one product with merged state; obligations that need no product (A5, C, fan-in, adapters) drop to one copy plus SMT |
| **Long-lived objects need bounded sequence checks** | an inductive module invariant covers every sequence |
| **Adapters are never verified** | layer 1 (plus layer 2 when it depends on reachable values) verifies them for all values, once adapters exist |

What it does **not** solve:

- **Intent errors.** A swapped argument or inverted polarity that is still realizable and
  consistent passes every check, bounded or not (several `accepted` rows in
  `datasets/README.md`). Those are caught by migrated tests, not interface checks.
- **Context-insensitive false alarms.** Check C quantifies over all producer inputs, not
  only those reaching the call site. Fixing that needs a caller-side invariant (layer 2
  over the caller), not a product.
- **Missing flows.** Edges are found syntactically; flows through client code, struct
  fields or the heap are still invisible (see `evidence/global_examples/`).
- **Unsupported C** (pointers inside structs, strings, type punning) stays unsupported.

## 5. Would the pipeline's results change?

| result today | after | why |
|---|---|---|
| **falsified** (counterexample) | unchanged | today's counterexamples come from complete in-bound paths of the real C, so they are real |
| **validated**, correct mapping, code with loops or arrays | → **certified** when the invariant is found | e.g. `datasets/`: libutf (16 validated), totp, gfc, libbase122, utf8, FastHamming |
| **validated**, but wrong beyond the bound | → **falsified** (new counterexample) | e.g. bigint's leading-zeros failure (`evidence/global_examples/`) needs a 10-digit string (`is_64_bit`); any bounded check with fewer than 10 digits reports it `validated`. bigint itself is outside semadapt's C subset today (pointer inside a struct) |
| **timeout / inconclusive** | may be decided either way | c-aces `xgcd` (64-bit `/`, `%` in a loop) is undecided within 30 s today |
| **accepted wrong mapping** (intent error) | unchanged | consistent and realizable; not an interface failure |
| check-C false alarm (context) | unchanged unless caller invariants are added | see §4 |

The effect on the pipeline:

1. **More certified, fewer validated:** the interface loop freezes contracts with real
   guarantees for code with loops and arrays, not only loop-free code.
2. **Fewer missed counterexamples** for conventions that only show at size: digit counts,
   buffer capacities, wrap-around after many iterations. Repairs happen earlier, before
   implementation.
3. **Faster rounds on clean code**: one-copy queries for A5, C, fan-in and adapters, and no
   quadratic pairing of paths.
4. **Adapter insertion becomes safe**: an inserted adapter would come with an unbounded proof.
   Today adapters are not inserted at all.

## 6. Plan

| step | what | unblocks |
|---|---|---|
| 1 | index-wise SMT encoding of DSL array terms (no `N` cap) | layer 1 |
| 2 | adapters as DSL terms on edges; prove them with layer 1 | adapter verification |
| 3 | CHC encoding of one C function from `cfront`; unary invariants with Spacer | layer 2; reachable-output domains for A5, C, fan-in |
| 4 | module invariants across an object's API (init / operations) | CircularBuffer-style protocols |
| 5 | lockstep self-product as CHCs with `Inv(loc, σ₁, σ₂)` | layer 3: unbounded B and D |
| 6 | statuses: `certified (proof)` vs `validated (bounded)`; keep bounded search as the first, cheap falsifier | reporting |

Start with steps 1–2 and 4 on `evidence/global_examples/`: `reverse` and `push_zero` are
pure layer-1 proofs, and CircularBuffer's `normalize_empty` is a module invariant plus a
layer-1 query.

## 7. Design constraints that keep this tractable

- **Mappings stay functional and index-wise**: no loops in α, β or adapters.
- **Rust values are compared up to a target-side equivalence** (capacity ignored, "any
  empty state"). Every obligation stays "two runs and compare" (∀∀). Genuinely relational
  contracts, with a choice of Rust value per C value, would require ∀∃ reasoning, which
  products alone don't decide.
- **Lockstep alignment first.** A misalignment means "look for a counterexample".
- **Decide divergence and undefined behaviour in `D`.** Relational proofs assume both runs
  terminate.
- **Bit-vectors:** Spacer is strongest on linear integer arithmetic; wrap-around needs
  bit-vector CHCs or explicit `mod 2^w`.

## 8. References (verify before citing)

- Barthe, Crespo, Kunz. *Relational Verification Using Product Programs.* FM 2011.
- Barthe, D'Argenio, Rezk. *Secure Information Flow by Self-Composition.* CSFW 2004.
- Sousa, Dillig. *Cartesian Hoare Logic for Verifying k-Safety Properties.* PLDI 2016.
- Shemer, Gurfinkel, Shoham, Vizel. *Property Directed Self Composition.* CAV 2019.
- Unno, Terauchi, Koskinen. *Constraint-Based Relational Verification.* CAV 2021 (∀∃).
- Komuravelli, Gurfinkel, Chaki. *SMT-Based Model Checking for Recursive Programs* (Spacer). CAV 2014.
- Bradley, Manna, Sipma. *What's Decidable About Arrays?* VMCAI 2006 (array property fragment).

# Agent Plan: Semantic Adapter Synthesis for C→Rust Migration Test Transport

## 1. Goal

Build a prototype that synthesizes a **semantic adapter** between a C function and its migrated Rust function, then uses that adapter to support **correct-by-construction test transport**.

The central object is not a variable-to-variable mapping. It is a transition-aware adapter:

\[
M=(D,\alpha,\gamma)
\]

where:

- \(D\) is the domain/precondition under which the C call is valid.
- \(\alpha\) maps a C pre-state + C arguments to the Rust pre-state + Rust arguments.
- \(\gamma\) maps the complete C transition (pre-state, return value, post-state) to the expected Rust observation/post-state.

Formally:

\[
D(\sigma_C,x_C) \Rightarrow
F_R(\alpha(\sigma_C,x_C))
=
\gamma(\sigma_C,x_C,F_C(\sigma_C,x_C)).
\]

The adapter must support **arity changes, representation changes, out-parameters, memory state, ADTs, and eventually higher-order values**.

The first milestone is **not** arbitrary C→Rust. It is a focused adapter-synthesis engine for a restricted but representative family of migrations.

---

## 2. Main Research Questions

### RQ1 — What should an adapter be?

Test whether \((D,\alpha,\gamma)\) is expressive enough for realistic C→Rust interface changes.

The adapter must permit:

- many C arguments → one Rust argument;
- one C argument → multiple Rust values;
- C arguments disappearing into a precondition or representation invariant;
- C out-parameters becoming Rust return values;
- C status code + out-parameter becoming `Option`/`Result`;
- C pointer + length becoming slice;
- C pointer + logical length + capacity becoming `Vec`-like logical state;
- C flag + payload becoming an enum/`Option`;
- C function pointer + context becoming a Rust closure;
- source pre-state affecting how source post-state maps to target output.

### RQ2 — Which adapter operators are specifically important for C→Rust?

Determine a small typed DSL that captures common migration idioms without becoming a general program synthesizer.

### RQ3 — Can the intended adapter be synthesized without adapting away a migration bug?

This is critical. A synthesizer that only asks, “Which adapter makes the current C and Rust functions equivalent?” can accidentally encode a target bug into the adapter.

Use independent evidence from:

- types;
- parameter roles;
- memory access patterns;
- source/target signatures;
- def-use and control dependence;
- C representation invariants;
- Rust ADT structure;
- ownership/mutability constraints;
- translation provenance when available.

Target behavior may constrain candidates, but **behavioral equivalence alone must not define the intended adapter**.

### RQ4 — Which memory operators make C→Rust uniquely difficult?

Investigate at least:

- pointer + logical extent → slice;
- pointer + length + capacity → `Vec` representation;
- mutable pointer → `&mut`/owned container;
- nullable pointer → `Option`;
- pointer offsets/subranges → subslices/ranges;
- aliasing and overlapping regions;
- ownership/lifetime changes;
- reallocation and pointer invalidation;
- out/in-out parameters;
- sentinel/status codes + memory outputs;
- frame conditions (locations that must remain unchanged);
- C undefined behavior and Rust panics/safety requirements.

---

## 3. Starting Point in Prior Work

Use Sharma, Hietala, and McCamant, **“Finding Substitutable Binary Code By Synthesizing Adapters”** (arXiv:1707.01536) as the algorithmic starting point:

- adapter-family search;
- CEGIS-style refinement;
- symbolic execution to find counterexamples;
- arity-changing argument adapters;
- return adapters.

Reference: https://arxiv.org/abs/1707.01536

The extension needed here is substantial: migration adapters must be **typed, source-level, state/transition-aware, representation-changing, and potentially higher-order**.

Also study:

- Hong & Ryu, **“Don't Write, but Return: Replacing Output Parameters with Algebraic Data Types in C-to-Rust Translation,” PLDI 2024** — especially output-parameter identification/classification and conversion to tuple/`Option`/`Result`. DOI: https://doi.org/10.1145/3656406
- Chen, Coughlin, Bond, **“&inator: Correct, Precise C-to-Rust Interface Translation,” PLDI 2026** — use its C→Rust type/ownership constraints as guidance for legal target interface forms. DOI: https://doi.org/10.1145/3808270

Do **not** claim adapter synthesis itself is novel. The target contribution is a richer migration-specific adapter model plus its use for counterfactual, correct-by-construction test transport.

---

## 4. Required Motivating / Regression Examples

These four examples must be expressible by the first design, even if Example 3 is implemented only in a later milestone.

### Example 1 — Status + out-parameter → `Option`

#### C

```c
// Returns 1 if found; otherwise returns 0 and leaves *pos unchanged.
int find_first(const int *a, size_t n, int target, size_t *pos) {
    for (size_t i = 0; i < n; ++i) {
        if (a[i] == target) {
            *pos = i;
            return 1;
        }
    }
    return 0;
}
```

#### Rust

```rust
fn find_first(a: &[i32], target: i32) -> Option<usize> {
    a.iter().position(|&x| x == target)
}
```

#### Required adapter

Input mapping:

\[
\alpha(a,n,target,pos)=(Slice(a,n), target).
\]

The C `pos` argument is not a Rust input.

Output/transition mapping:

\[
\gamma(pos_{pre},ret,pos_{post})=
\begin{cases}
Some(pos_{post}) & ret=1\\
None & ret=0 \land pos_{post}=pos_{pre}.
\end{cases}
\]

This example demonstrates why a simple return adapter \(R(ret_C)\) is insufficient: the successful Rust value comes from a C **memory side effect**, while the failure case requires a **frame condition** preserving old `pos`.

#### Required synthesis capability

- detect `pos` as an out/in-out parameter;
- infer that writes to `pos` occur only on the success path;
- infer `ret` as a success discriminator;
- synthesize `OptionIf(ret != 0, post(*pos))`;
- synthesize/check frame condition `ret == 0 => post(*pos) == pre(*pos)`;
- synthesize `(a,n) -> Slice(a,n)`.

---

### Example 2 — Buffer + logical length + capacity → `Vec`

#### C

```c
// Precondition: *len < cap; a has storage for cap integers.
void append(int *a, size_t *len, size_t cap, int value) {
    a[*len] = value;
    ++*len;
}
```

#### Rust

```rust
fn append(a: &mut Vec<i32>, value: i32) {
    a.push(value);
}
```

#### Required adapter

Domain/precondition:

\[
D: *len < cap \land valid\_storage(a,cap).
\]

Input abstraction:

\[
\alpha(a,len,cap,value)=
(VecView(a[0:*len],cap),value).
\]

`cap` need not become an explicit Rust argument. It can constrain validity/capacity of the abstract representation.

Post-state relation:

\[
Vec_{post}=a_{post}[0:*len_{post}].
\]

The source transition implies:

\[
*len_{post}=*len_{pre}+1
\]

and

\[
a_{post}[*len_{pre}]=value.
\]

#### Required synthesis capability

- detect pointer + mutable logical length + capacity as a buffer representation;
- distinguish **logical extent** from allocated capacity;
- move `cap` into \(D\) / representation metadata instead of forcing an argument match;
- synthesize a logical `VecView`/sequence abstraction;
- reason about heap writes and length mutation jointly.

This is a key C→Rust memory case.

---

### Example 3 — Function pointer + context → closure

#### C

```c
void apply(int *a, size_t n,
           int (*f)(int, void *), void *ctx) {
    for (size_t i = 0; i < n; ++i) {
        a[i] = f(a[i], ctx);
    }
}
```

#### Rust

```rust
fn apply(a: &mut [i32], mut f: impl FnMut(i32) -> i32) {
    for x in a {
        *x = f(*x);
    }
}
```

#### Required adapter

\[
\alpha(a,n,f,ctx)=
(SliceMut(a,n), Closure(f,ctx))
\]

where

\[
Closure(f,ctx)=\lambda x. f(x,ctx).
\]

#### Required synthesis capability

- detect that `ctx` is repeatedly passed unchanged to `f`;
- group `(f,ctx)` into a closure-like object;
- synthesize a higher-order adapter term;
- preserve mutation of the sequence.

For v1, this may be implemented with a restricted callback DSL rather than arbitrary C callbacks.

---

### Example 4 — Flag + payload → `Option`

#### C

```c
int clamp_upper(int x, int has_limit, int limit) {
    return has_limit && x > limit ? limit : x;
}
```

#### Rust

```rust
fn clamp_upper(x: i32, limit: Option<i32>) -> i32 {
    match limit {
        Some(bound) => x.min(bound),
        None => x,
    }
}
```

#### Required adapter

\[
\alpha(x,has\_limit,limit)=
(x, OptionIf(has\_limit \neq 0, limit)).
\]

#### Required synthesis capability

- detect that `has_limit` acts as a discriminant guarding the semantic relevance of `limit`;
- synthesize a Rust algebraic value from multiple C scalars;
- support conditional constructors such as `OptionIf`.

---

## 5. Adapter DSL

Implement a **typed DSL**. Do not search arbitrary expressions.

### 5.1 Input/state terms

Initial DSL:

```text
E ::= Var(x)
    | Const(c)
    | Cast(E, T)
    | Tuple(E...)
    | Field(E, f)
    | Deref(E)
    | Slice(E_ptr, E_len)
    | SliceMut(E_ptr, E_len)
    | Prefix(E_ptr, E_len)
    | Range(E_lo, E_hi)
    | OptionIf(P, E)
    | ResultIf(P, E_ok, E_err)
    | VecView(E_ptr, E_len, E_cap?)
    | Closure(E_fun, E_ctx)          // later milestone
```

### 5.2 Predicates / domain constraints

```text
P ::= E == E
    | E != E
    | E < E
    | E <= E
    | NonNull(E)
    | ValidRegion(ptr, len)
    | ValidCapacity(ptr, cap)
    | Disjoint(region1, region2)
    | Frame(region)
    | And(P...)
    | Or(P...)
    | Not(P)
```

### 5.3 Transition/output terms

These terms may refer to both pre- and post-state:

```text
O ::= Return
    | Pre(E)
    | Post(E)
    | Tuple(O...)
    | Some(O)
    | None
    | Ok(O)
    | Err(O)
    | If(P, O, O)
```

Important: **`Pre` and `Post` are first-class**. This is the main extension required by cases such as `find_first`.

---

## 6. Static Semantic-Role Analysis

Before synthesis, classify source and target values into semantic roles. This prunes the adapter search space.

### C-side roles

Detect:

- scalar input;
- pointer input;
- pointer + loop/access bound;
- nullable pointer;
- out-parameter;
- in/out parameter;
- status/discriminant return;
- status/discriminant argument;
- payload guarded by a flag;
- logical length;
- capacity;
- pointer offset;
- function pointer;
- callback context;
- ownership-like allocation/deallocation role;
- aliased vs unique access;
- locations written on each path.

Use:

- type information;
- def-use chains;
- memory read/write sets;
- control dependence;
- loop bounds;
- path-sensitive writes;
- pointer arithmetic;
- call-site usage.

### Rust-side roles

Detect:

- slice / mutable slice;
- `Vec` / collection;
- `Option` / `Result`;
- tuple return;
- closure / callable;
- immutable/mutable borrow;
- ownership transfer;
- iterator/collection traversal;
- collection length/capacity;
- structured return fields.

Use these roles only to produce **candidate adapter skeletons**. Do not treat them as the final mapping.

---

## 7. Synthesis Algorithm

### Inputs

- C function \(F_C\);
- Rust function \(F_R\);
- their API alignment (given manually for v1);
- C and Rust static analyses;
- typed adapter grammar.

### Output

A candidate migration adapter:

\[
M=(D,\alpha,\gamma).
\]

### Algorithm

1. **Parse/lower both functions.**
   - C: Clang/LLVM-based representation.
   - Rust: MIR or a simplified extracted semantic IR.

2. **Extract semantic roles and symbolic summaries.**
   - branch/path conditions;
   - return expressions;
   - memory read/write sets;
   - loop/index relations;
   - pre/post values of candidate memory locations.

3. **Generate adapter skeletons from role pairings.**
   Examples:
   - pointer + bound ↔ slice ⇒ `Slice(ptr,bound)`;
   - flag + payload ↔ `Option<T>` ⇒ `OptionIf(flag,payload)`;
   - out-param + status ↔ `Option<T>` ⇒ transition-level `If(Return != 0, Some(Post(*p)), None)`;
   - pointer + length + capacity ↔ `Vec<T>` ⇒ `VecView(ptr,*len,cap)`;
   - function pointer + stable context ↔ closure ⇒ `Closure(f,ctx)`.

4. **Enumerate or synthesize holes jointly.**
   Treat all adapter components as one candidate tuple. Do not synthesize arguments independently.

5. **Check candidate constraints symbolically.**
   Use a product/symbolic checker to find a state satisfying \(D\) where the candidate mapping contradicts the two implementations or local semantic obligations.

6. **CEGIS refinement.**
   - if counterexample found: add it to the synthesis constraints and eliminate candidate adapters;
   - otherwise: return the surviving adapter, together with the evidence/obligations it satisfies.

7. **Do not equate “no counterexample found” with a proof of intendedness.**
   Track which parts of the adapter are supported by independent static/interface evidence versus merely behavioral consistency.

### Pseudocode

```text
SYNTHESIZE-ADAPTER(C, R):
    SC := summarize(C)
    SR := summarize(R)

    rolesC := infer_roles(SC)
    rolesR := infer_roles(SR)

    G := instantiate_typed_adapter_grammar(rolesC, rolesR)
    constraints := static_interface_constraints(SC, SR)

    loop:
        M := synthesize_candidate(G, constraints)
        if M == NONE:
            return FAIL

        cex := find_semantic_counterexample(C, R, M)
        if cex == NONE:
            return M

        constraints += encode(cex)
```

---

## 8. Preventing the Adapter from Hiding a Migration Bug

This is a core research problem.

Bad strategy:

```text
Find any M such that Rust(M(C-input)) behaves like C.
```

If Rust accidentally drops the final element, the synthesizer might simply infer:

```text
(ptr,n) -> slice(ptr,n-1)
```

and encode the bug into the adapter.

Therefore rank/constrain candidate adapters using an **intendedness prior** independent of target behavioral agreement.

Candidate sources of intendedness:

1. **Type-shape constraints** — e.g. a C pointer repeatedly indexed on `[0,n)` strongly supports `Slice(ptr,n)`.
2. **Usage constraints** — loop bounds and memory accesses reveal logical extent.
3. **Rust type semantics** — `Option`, `Vec`, slice, tuple, closure imply specific abstract roles.
4. **Minimality / canonicality** — prefer direct `Slice(ptr,n)` over arbitrary arithmetic variants unless evidence requires otherwise.
5. **Ownership/borrowing legality** — use constraints inspired by &inator.
6. **Translation provenance** — if available, use source-to-target AST/dataflow correspondences.
7. **Cross-operation consistency** — an adapter for one API operation should agree with adapters for related operations on the same abstract object.

This should be treated as a first-class experiment, not an implementation detail.

---

## 9. C→Rust-Specific Adapter Families to Investigate

Prioritize by likely frequency and feasibility.

### Tier 1 — Implement first

1. **Pointer + length → slice**
   ```text
   (T*, n) -> &[T] / &mut [T]
   ```

2. **Status + out-param → `Option` / `Result` / tuple**
   ```text
   int + T* out -> Option<T>
   int + T* out -> Result<T,E>
   multiple out params -> tuple
   ```

3. **Flag + payload → `Option<T>` / enum**

4. **Integer/sign/width casts**

5. **Sentinel / NULL → `Option`**

6. **Pointer + length + capacity → logical `Vec` view**

7. **Subrange pairs → `Range` / subslice**

### Tier 2 — Add after Tier 1

8. **Struct-of-fields ↔ tuple/record/ADT**

9. **Error code / `errno` ↔ `Result`**

10. **Owned heap pointer ↔ `Box<T>` / `Vec<T>`**

11. **Multiple source fields/arguments ↔ one target ADT**

12. **Frame-condition adapters**

### Tier 3 — Harder research extensions

13. **Function pointer + context ↔ closure**

14. **Aliased C pointers ↔ shared/interior-mutable Rust state**

15. **Overlapping buffer views**

16. **Recursive heap structures ↔ Rust collections**

17. **Reallocation-sensitive mappings**

18. **Lifetime-sensitive adapters**

---

## 10. Why Memory is Difficult

Do not model raw pointer identity as the primary semantic object. Prefer **logical regions and views**.

For a pointer \(p\), infer candidate region descriptors such as:

\[
Region(p,n),\quad Prefix(p,n),\quad Subrange(p,l,h).
\]

The main difficulties are:

- **Unknown extent:** a `T*` does not encode length.
- **Aliasing:** two pointers may represent overlapping state.
- **In/out state:** a pointer can encode both an argument and an output.
- **Capacity vs logical length:** `append` demonstrates that allocated storage and logical contents differ.
- **Pointer arithmetic:** source may expose interior pointers instead of base + index.
- **Ownership:** Rust interface meaning depends on whether C state is owned, borrowed, shared, or aliased.
- **Lifetime:** a valid transport may depend on relationships among pointer lifetimes.
- **Reallocation:** `Vec::push` may move storage even though C updates an existing buffer.
- **Undefined behavior:** mapping obligations must be restricted to defined C executions / explicit source preconditions.

For v1, model regions extensionally by their logical contents and relevant metadata, not concrete addresses.

---

## 11. Correct-by-Construction Test Transport (Next Stage)

After synthesizing an intended adapter \(M\), define a nearby counterfactual adapter \(\widetilde M\).

Example:

```text
Slice(a,n) -> Slice(a,n-1)
```

When possible, derive a source-domain perturbation \(\delta\) such that:

\[
\widetilde\alpha = \alpha \circ \delta.
\]

Then synthesize a source test by solving:

\[
Obs_C(F_C(x)) \neq Obs_C(F_C(\delta(x))).
\]

Use a source/source product program or symbolic execution to find \(x\).

Finally transport the source test through the **original** adapter:

\[
t_R = M(t_C).
\]

The Rust oracle is therefore derived from the source oracle through \(\gamma\), not independently guessed.

The target test checks a pointwise instance of the migration correctness condition.

---

## 12. Milestones

### Milestone A — DSL and hand-specified adapters

Implement the DSL and manually encode the four examples.

Acceptance criteria:

- all four examples are representable;
- `Pre`/`Post` state and frame conditions work;
- adapter type checker rejects invalid compositions.

### Milestone B — Static role inference

Implement role detection for:

- pointer + bound;
- out/in-out param;
- status return;
- flag + payload;
- logical length/capacity;
- function-pointer + context pattern.

Acceptance criteria:

- correct skeleton generated for Examples 1, 2, and 4;
- Example 3 recognized as a closure candidate.

### Milestone C — Adapter synthesis

Implement CEGIS over the DSL.

Acceptance criteria:

- synthesize the intended mappings for Examples 1, 2, and 4 from skeletons with holes;
- return multiple candidates if evidence is genuinely ambiguous;
- report which constraints distinguish candidates.

### Milestone D — Counterfactual source test generation

Implement counterfactual mutations and source/source relational solving.

Acceptance criteria:

- generate a boundary test for `Slice(a,n)` vs `Slice(a,n-1)`;
- generate success/failure tests for out-param → `Option` mappings;
- transport generated C tests into executable Rust tests.

### Milestone E — Broader benchmark

Collect C→Rust migration pairs containing the Tier-1 idioms.

Evaluate:

- adapter synthesis success rate;
- ambiguity rate;
- synthesis time;
- test transport validity;
- migration bugs exposed by counterfactual tests;
- cases where behavioral synthesis would adapt away a bug but intendedness constraints prevent it.

---

## 13. Evaluation Questions

1. **Expressiveness:** what fraction of real C→Rust API changes fit the DSL?
2. **Automation:** how often can adapters be synthesized with no manual mapping beyond function alignment?
3. **Precision:** how often is the intended mapping uniquely recovered?
4. **Bug masking:** how often does unconstrained adapter synthesis choose a bug-compensating adapter?
5. **Static evidence:** which constraints most effectively recover intended adapters?
6. **Memory complexity:** which pointer/region idioms cause synthesis failure?
7. **Testing value:** do counterfactual adapter mutations generate tests that expose real/held-out migration errors better than generic mutation or LLM test generation?

---

## 14. Scope / Non-goals for v1

Do not initially solve:

- arbitrary whole-program C→Rust equivalence;
- arbitrary aliasing;
- concurrency;
- arbitrary C undefined behavior;
- arbitrary callbacks/closures;
- arbitrary recursive heap transformations;
- automatic function alignment across an entire codebase.

Start with single aligned functions and explicitly defined source preconditions.

---

## 15. Expected Technical Contribution

The intended contribution is:

> Extend classic adapter synthesis from mostly value/interface adapters to **typed transition-level semantic adapters for C→Rust migrations**, where adapters may merge/split arguments, abstract memory regions, consume preconditions, translate side effects into ADT returns, and construct higher-order values. Use these adapters as the semantic transport layer for counterfactual source-side test generation and correct-by-construction target test transport.

The strongest distinguishing ideas are:

1. **Transition-aware output adapters** using pre-state + post-state + return value.
2. **Migration-specific representation adapters** such as `(ptr,len) -> slice` and `(ptr,len,cap) -> Vec`.
3. **Intendedness constraints** preventing synthesis from hiding target migration bugs.
4. **Counterfactual mutation of the synthesized adapter** to derive source-language test obligations.
5. **Transport of the source oracle into Rust** instead of independently synthesizing a target oracle.


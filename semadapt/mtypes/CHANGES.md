# mtypes checker: changes

## Relations removed: identity types only

A slot's Rust value is its C value. A relation other than identity (`x' == x`), `len_of` (a length a
slice absorbs), parameter groups, `"signature"`, struct relations / invariants, `requires` and `enums`
make a proposal invalid ("not supported: nothing checks them"), and the propose prompt offers identity
types only (a C (pointer, length) pair is a slice and a `usize`; `fn` types match C function pointers
one for one). Removed: `relations.py` (the relation parser, `type_layer_doc`), the slots whose flows a
relation left unchecked ("relations off" opaque statements), the relation grammar of the invalid
feedback, `Proposal.refined/absorbed/field_len`. Kept: `csem.relation_formula`, which the checker uses
for its own value sets (a wrapping integer `v' == v % 256`). For one run the relations were a switch
(`--no-relations`); the main run, eval/mtypes_types_no_relations (98/100, every accepted proposal checked
in full), was made with it, and today's checker gives its verdicts, reports, prompts and feedback
unchanged. The 99/100 run with relations (eval/mtypes_types_null_rules_full, below) was removed from the
tree. Stage 2 (counterfactual_tests) read a slice's length from `len_of`: without it, a slice parameter
is not recordable (tests marked xfail; pending).

## Branch `mtypes-ablation`: only the checker of the 99/100 run (eval/mtypes_types_null_rules_full)

The branch keeps only what that run used: the type layer with every addition of the rules deck, rule
Null-Live (dead constant stores) and rule If-Let (NULL narrowing of variables and fields). Removed: the
refinement layer (`refine.py`, `refine_logic.py`: relations as VCs, path facts), value ranges, the
condition switches (`config.py`, `run.py --config`), `--feedback minset`, `--batch`, `--fake`,
`--no-pin`, the full-checker comparison (`status_all_on`), and the CLI's `--pin` (`pinned.py`,
`fixed.py`). Relations are still read by the type layer: `relations.py` holds the relation parser and
`type_layer_doc` (which relations leave their slot's flows unchecked: counted as opaque, reason
`relations off` as in the run's reports); core.relation_formula reads a scalar slot's relation.
Replaying the run's 199 committed replies through the minimal run.py rebuilds all 199 prompts exactly.

## Branch `mtypes-generics-relations`, part 5: read-only constant tables (`cfront.py`, `lower.py`, `rules.py`, `refine.py`)

* `cfront`: a file-scope `static const T t[n1][n2]... = {..}` of integers (N ≥ 2 dimensions) is
  recorded as a `CTable` with `dims` and its values flattened row by row (missing initialisers 0) in
  the new `CProgram.nd_tables`. `tables` (1-D, used by the interpreter and the CBMC harness) and
  `mutable_globals` are unchanged: the N-D table is still listed there, so the other pipeline is
  unaffected. (Before, the `const` of an N-D table was looked for on the outer declarator, where it is
  not, and the table was only a mutable global.)
* `lower`: a read `t[i]` / `t[i][j]` of a read-only table (1-D `tables` or N-D `nd_tables`) indexed in
  every dimension, not shadowed by a local, is a new statement `TableRead(x, table, lo, hi)`: a value of
  the element type between the table's least and greatest value (the indices are lowered for what
  they compute). Before, the read and the statement holding it were opaque.
* type layer: the value is the element type's default Rust type (`uint8_t` → u8), with its value range;
  a copy into a named local is checked. Refinement layer: an unknown value of the element type (the
  encoding of an opaque value of that type).
* Opaque statements over the 100 projects: 2154 → **1373 (3.0%)**; among relevant statements 5.0% →
  3.1%; projects with none 38 → 40. merkle-tree-c's unrolled blake2b (782 opaque statements reading
  `blake2b_sigma`) is now fully lowered and its accepted proposal stays accepted (check ≤ 9 s).
* Regression over 718 saved proposals: 2 change (gorilla-paper-encode: a local `n` that now reaches a
  checked flow is untyped in old proposals); one repair round typed it: 99 of 100 accepted.
* Tests: `test_constant_tables_are_read_as_their_element_type`; the cfront-dependent suites of the
  other pipeline pass (607 tests).

## Branch `mtypes-generics-relations`, part 4: float compound assignments (`lower.py`)

* `a[i] op= e`, `p->f op= e` and `x op= e` were lowered (load, operate, store) only for integers; on a
  float (`f[i].y -= m * 9.81`, `c[0] += a[k] * b[k]`, `s += a[i]`) they were opaque. `_compound_type`
  gives the type C computes in (usual arithmetic conversions: the wider float; a shift stays
  integer-only), so float compound assignments are lowered and checked like integer ones.
* Opaque statements over the 100 projects: 2167 → 2154. The bulk of the "stored value" opaque
  statements has other causes, left as they are: merkle-tree-c's 782 read the global 2-D constant table
  `blake2b_sigma` (globals are not modelled; `CProgram.tables` holds 1-D tables only), and
  matrix_multiplication's 261 read AVX vectors (`__m256 m_c`).
* More locals become relevant (they now flow into checked stores), so 17 saved proposals of satc,
  avalanche and matrix_multiplication became invalid ("no type for relevant variable"); one to three
  repair rounds (gpt-6.1-sol, `--history`) typed them and all three are accepted again: 99 of 100.
* Test: `test_float_compound_assignment_is_lowered`.

## Branch `mtypes-generics-relations`, part 3: unsized coercion to `dyn Any` (dict)

* `core._compat`: behind a pointer (`Box`, `&`, `&mut`, `Rc`), a sized type is accepted where
  `dyn Any` is expected, with a note "unsized coercion" (`Box<Dict>` for `fn(Box<dyn Any>)`: C's
  `free(void *)` taking any object, dropped). Only `Any`, which every 'static type implements; another
  trait (`dyn Display`) stays incompatible, as do unsized types (`[u8]`) and values not behind a pointer.
* dict: the LLM's `dict_destroy(dict: Box<Dict>)` with the allocator's `free: fn(Box<dyn Any>)` was
  rejected only by this; it is accepted (the refinement layer reports 105 statements it cannot see in
  dict, so this is mostly a type-level result). libutf was repaired by the LLM in 2 rounds (a local
  `start` that `p - start` made relevant). Best proposal per project: **99 of 100** accepted; mvptree
  (a C bug) remains.
* Regression over all 713 saved proposals: 5 change, each only losing conflicts that were this
  coercion (Simple-Config ×4, dict).
* Test: `test_unsized_coercion_to_dyn_any_only`.

## Branch `mtypes-generics-relations`, part 2: pointers into arrays (worsp, chtrie)

A general change to how the refinement layer models C pointers and to the relation language; no
project-specific case. Exactly what is added:

### F. Pointer model (`refine_logic.py`: `PADD`, `POFF`, `PBASE`, `padd_facts`; `refine.py`: `Enc.padd`)

* Before: `&a[i]` and `p + k` were uninterpreted functions *per copy of the C state* (`&[]@k`,
  `ptradd@k`), so two states with the same base and index could disagree on the address, and "which
  element" was never determined (VC3 "need Some(p1) and Some(p2)").
* Now both are one function `PADD(base, k)` shared by all states (an address is computed from its base
  and offset; the memory's contents stay per state), with facts per term: same allocation as the base
  (`PBASE`), offset `POFF(base) + k`, and the base itself for k = 0.
* Pointer `<`, `<=`, ... compare offsets (C orders pointers into one array); each pointer comparison
  adds the true fact "same allocation and same offset ⇒ same pointer".
* `p - q` on two pointers (C code) is `POFF(p) - POFF(q)`; `p - n` keeps its sign (part 1, E).

### G. Pointer difference in C code (`lower.py`, `rules.py`)

* `p - q` with two pointers was an opaque "pointer operation"; it is now `Prim(x, "-", p, q)` of C type
  ptrdiff_t, typed `isize` by the type layer (a note: "a pointer difference"), so its flows are checked.
  Its operands become relevant locals where they reach a checked flow.

### H. Relation language (`refine_logic.py`: parser, `encode`; `report.py`: RELATION_GRAMMAR)

* `p - q` for two C pointers: the elements between them; a relation using one also states that both
  point into one array (conjoined to the relation, not assumed as a background fact).
* `p + k`, `&a[k]` (address of a C place, encoded as the C code's `&place`) as pointer terms; a pointer
  equality with an offset (`p == B + k`) is an equation on allocation and offset.
* C casts `(T) e`: to an integer type, C's conversion (wrap; `(bool)`: `!= 0`); to a pointer type, the
  same pointer. Recognised only when the parenthesised words are C type words and an expression
  follows (`(x)` stays a parenthesised name).
* The prompts' grammar describes these, and pointer indices with the invariant they need; the
  type-layer parse error no longer claims casts and `&` are unsupported.

### I. Reading through an index pointer (`refine.py`: `index_base`, `index_elem_inst`)

* A pointer declared an index into a C array B — relation `p' == p - B`, `p - B == p'`, `p == B + p'`
  or `p == p' + B`, on a field or a slot — read as `*(p + k)` is element `p' + k` of B's Rust sequence
  (identity under the element type), when B's Rust value is a sequence: the same rule as `B[i]`, keyed
  on the declared relation.

### J. Where relations are checked (`refine.py`: `type_layer_doc`, spec; `rules.py`)

* A field relation that names other fields of its struct (`"idxptr": {"relation": "idxptr' == idxptr -
  idxpool"}`) goes to the refinement layer, where every field of the object is in scope (as in the
  struct's `"relations"`); so do relations using `&` or casts.
* An `"invariant"` written in a field's entry is conjoined to the struct invariant (it was ignored).
* The type layer leaves `*p` / `p[i]` of a slot that has a relation and an integer Rust type (a
  pointer represented by an index) to the relation check; any other error on such a slot stays (an
  earlier version also skipped field access through any related slot, which hid a real conflict in
  dict; caught by the regression and narrowed).
* A conflict on a pointer-offset relation (not total, or a store with no Rust value) says that the
  offset needs an invariant keeping the pointer in the array.

### Effect

| | before (part 1) | after |
|---|---|---|
| worsp after 2 repair rounds (`--history`) | rejected | **accepted** |
| chtrie after repair rounds | invalid | **accepted** (`idxptr: usize`, `idxptr' == idxptr - idxpool`, invariant `idxptr - idxpool >= 0 && idxptr - idxpool <= maxn`; 11 VCs, 0 failed) |
| best proposal per project, 100 projects | 96 | **98** |

worsp's acceptance comes from F: with the view `memory_pool' == memory_pool[0..50]` the pool's base is
fixed by the Rust value, so `&context->memory_pool[i]` is one address in both compared states (the
old per-state address symbols made that undecidable); a pool without such a relation is still
rejected (`tests`: the stack/pool checks).

Regression over all 694 saved proposals: see the regression note in the commit message.

Tests (`tests/test_mtypes.py`): `test_pointer_into_an_array_as_an_index`,
`test_pointer_index_relations_still_reject` (pop without the emptiness check; a relation that is not an
index; an invariant allowing top before pool), `test_pointer_index_relation_spellings_and_field_invariant`,
`test_relation_syntax_casts_address_of_and_pointer_difference`.

## Branch `mtypes-generics-relations` (2026-11-23): generics, array decay, pointer subtraction

Exactly what this branch adds, file by file:

### A. Generic functions (`generics.py` new; `rules.py`; `report.py`)

* **Proposal syntax.** A function entry may list type parameters, written as in Rust:
  `"generics": ["T"]`, `["T: Copy"]` (the trait bound is dropped: traits are not modelled),
  `["'a", "T"]` (a lifetime is skipped: lifetimes are read from the types). An entry that is neither
  is an error; a parameter named like a migrated struct is an error. Stored in `Proposal.generics`.
  (The LLM had already started writing `"generics"` in eval/mtypes_llm_v4; it was ignored until now.)
* **Inside the function** T is an opaque named type: T values move, nothing else fits them.
* **At each call** (`_FunctionRules.instantiate`) every type variable is bound by unifying the
  callee's parameter types with the arguments' types (`generics.unify`: `&mut [T]` with `&mut [u32]`,
  `fn(&T, &T) -> i32` with a comparator's fn type, `Queue<T>` with `Queue<u32>`, `&[T]` with
  `&Vec<u8>`), and a variable only the result mentions by the destination's type. The call is checked
  against the instantiated parameters and result: Derived references owned by the callee
  (`Γ(base of sort at use:13)`), so a core still blames the callee's signature. A note records the
  instance (`sort<T = u32>`); an unbound variable stays opaque.
* **Signatures** print the type parameters: `fn sort<T>(base: &mut [T], cmp: fn(&T, &T) -> i32)`.
* **Prompt**: the propose prompt explains `"generics"` and `{"size_of": "T"}`.

### B. Generic structs (`rules.py`: `parse_proposal`, `nav`)

* A struct's type parameters are listed (`"generics": ["T"]` in the struct entry) or are the
  arguments of its Rust name that are bare upper-case identifiers and not a known type
  (`"rust": "Queue<'a, T>"`; in `Pair<CbmtNode>` CbmtNode is a struct, not a parameter):
  `Proposal.struct_generics`, `generics.declared`.
* A field read through an instance (`q->data` with `q: &Queue<u32>`) has the field's type with the
  parameters bound to the instance's arguments (`generics.instance_binding`): a Derived reference
  owned by the struct. Through the generic struct itself (`Queue<T>` inside a generic function) the
  field keeps its own type.

### C. Element size of a type parameter (`rules.py`)

* `{"size_of": "T"}` for a C parameter (beside a `void *`: `size_t width`) or a struct field (a
  generic queue's `width`): it has no Rust parameter or field (Rust knows `size_of::<T>()`); inside C
  it is a usize. T must be a type parameter of the function. `Proposal.size_of`, `field_size_of`;
  signatures leave it out like `len_of`.
* `base + i * w` (or `w * i`), w such a size (a parameter, or a temporary loaded from such a field),
  is element i of base (`_FunctionRules.element_index`): an `ElemAddr`, resolved where it is used
  like `&a[i]` (`left: &mut T` is the element, `&mut [T]` the sub-slice).
* At a call the argument for a size_of parameter must be the size of the type T is bound to there
  (`check_size`): a constant that differs from a scalar's size is a hard conflict ("argument 3 is 8,
  the size of the elements, but T = u32 here, whose size is 4"); a struct's size is not computed (a
  note says it is taken to be size_of::<T>()); a caller forwarding its own element size is fine.

### D. An array passed for one element (`rules.py`, `_FunctionRules.first_element`)

* A sequence argument (`tree->nodes: &mut [CbmtNode]`) for a parameter that takes one element of
  that type (`src: &CbmtNode`) is the pointer to its first element, `&a[0]`, as in C (with a note).
  Applies to direct calls, generic or not.

### E. Pointer subtraction kept its sign (`lower.py`, `refine.py`) — a soundness fix

* `p - n`, `p--`, `--p`, `p -= n` (and on a field: `*--st->top`) were lowered as additions: the
  operator was not recorded. `PtrArith` now has `sub`; the lowered text prints `p - n`; the
  refinement layer encodes the offset negated in a signed 64-bit type. No verdict of the 100 v4
  proposals changes.

### Effect

| | before (product-programs) | this branch |
|---|---|---|
| merkle-tree-c, its v4 proposal (which used `"generics"`) | 45 cores | 3 cores |
| merkle-tree-c after 2 repair rounds (gpt-6.1-sol, `--history`) | rejected | **accepted** |
| best proposal per project, 100 projects | 95 accepted | **96 accepted** |
| v4 finals, other 99 projects | — | no verdict change |

The accepted merkle-tree-c proposal: `CbmtQueue<'a, T>`, `CbmtBuffer<'a, T>` with
`data: &'a mut [T]`, `cbmt_simple_bubble_sort<T>(base: &mut [T], cmp: fn(&T, &T) -> i32)` with
`width: {"size_of": "T"}`; every call is instantiated (`cbmt_queue_init<T = u32>`, …).

Not addressed: dict (its allocator's `free` takes four different types: in Rust that is `Drop`,
not a generic function pointer); worsp and chtrie (pointer-into-array relations: needs a pointer
model with offsets in the refinement layer, see the design note); mvptree (a C bug).

Tests (`tests/test_mtypes.py`): `test_generic_function_is_instantiated_per_call`,
`test_size_of_argument_must_be_the_element_size`, `test_generic_struct_fields_are_instantiated`,
`test_generics_list_accepts_rust_spelling`, `test_array_argument_for_one_element_is_its_first_element`,
`test_pointer_subtraction_keeps_its_sign`.

## 2026-11-20 … 2026-11-23: unchecked flows, C operand typing, speed, repair history

Measured on the final proposals of `eval/mtypes_llm_v4` (100 projects) unless stated otherwise.

### 1. Rule Op (hard): a flow out of an operator Rust does not have (`rules.py`, `smt.py`, `report.py`)

Before: `t := y op z` with TyOp undefined (`i32 + u32`) was a soft violation and left `t` untyped, so
every hard constraint on t's value (return, call argument, copy or store into a typed slot) was
silently skipped: `return sum + steps` with mismatched operand types accepted any result type.

Now such a temporary is recorded (`_FunctionRules.ill`, propagated through temporaries computed or
copied from it; not through comparisons, whose bool is typed whatever the fix), and each hard flow
out of it is a constraint `Op` with a constant false verdict over the operand types (encoded like
`Lifetime`, so the core names every operand slot). It is left out of the conversion list.

### 2. C operand typing before TyOp (`_FunctionRules.c_operands`, `tyop`)

C typing facts that Rust spells differently; each is a note (a lossless local spelling), not a
violation:
* **lossless widening**: an operand whose Rust type holds only values of the other operand's type is
  `y as T` (`pos += idlen` with i64, u8; `u32 | u16`; `f64 * i32`; `f32 + f64`): the value C computes.
  Operands neither of which holds the other (`i32` with `u32`) are left to TyOp / rule Op;
* a comparison used as an arithmetic operand is C's int 0/1: `(a > b) as T` (carrays' `gca_cmp`);
* an integer literal with a float operand is that float (`hw * 2` → `hw * 2.0`; exact values only);
* a negative literal in `& | ^` with an unsigned operand is converted by C (`w ^ ~0` → `w ^ !0`);
* `~` on an unsuffixed literal stays context-typed like `1 << i` (`w & ~(1 << i)`);
* literal op literal uses C's usual arithmetic conversions (`180 / 3.14159` is a double, was i32).

### 3. Writes to a struct passed by value (`rules.py`, store rule)

"writes through it are lost to the caller (passed by value)" now applies only when the C parameter
is a pointer: a C struct passed by value is a copy in C too (bigint's `bigint_delete(bigint n)`).

### 4. Opaque statements in `dead_constant_stores` (`lower.py`)

An opaque statement reads the variables its C text names (no text: every variable, as before), and
an opaque assignment `x := <unseen value>` overwrites x; a variable whose address appears in an
opaque text (`f(&x)`) is escaped. satc's `double *nw = NULL; nw = alloca(..)` made the NULL live.

### 5. Field-wise identity relations (`__init__._fieldwise_identity`)

A slot relation every conjunct of which is `x' == x` or the same field chain on both sides
(`node'.code == node->code`, `dict'.key.size == dict->key.size`), over fields of the slot's C struct,
says what the struct mapping says: it is read as the plain type, with a warning. (The relation
language has no fields on the Rust side, so dict's proposals were invalid.) Where fields are left out
the default is stronger, so checking it is conservative.

### 6. Speed (`smt.py`, `lower.py`; no verdict change)

* `check` and `constraint_verdicts` encode one hard constraint per distinct formula (`_distinct`,
  `_key`: rule, function, both sides, `more`, constant verdict); `gen.hard` is unchanged and a
  duplicate's verdict is its representative's. merkle-tree-c's unrolled blake2b_compress: 14657 hard
  constraints, 914 distinct.
* `dead_constant_stores` tracks liveness only for variables with a constant store, once per function.
* merkle-tree-c: check 30 s → 6 s, `check_record` 295 s → 9 s; all 100 projects 61 s → 35 s.

### 7. Repair prompts with history (`eval/mtypes_llm/run.py --history`)

Each repair prompt also lists every previous round: verdict, checker findings, and the slots changed
from the round before ("struct csvfield.len: usize -> i32"), with a hint that undoing an earlier
change means two conflicts pull one value two ways. The full source and the full latest proposal
stay in the prompt.

### Effect

| checker / loop                                   | accepted |
|--------------------------------------------------|----------|
| before (v4 finals)                               | 89       |
| this checker on the v4 finals (no LLM)           | 86       |
| + 3 repair rounds (gpt-6.1-sol)                  | 91       |
| + 3 repair rounds with `--history`               | 94       |
| + opaque-statement fix (satc, no LLM)            | 95       |

Remaining: merkle-tree-c and dict (C `void *` polymorphism: generic queue / sort / allocator
`free`), worsp and chtrie (pointer-into-array relations: `obj = pool[index]`,
`idxptr == &base[offset]`), mvptree (a real C bug: `sort_points` frees the caller's `&binlengths`
with `free(counts)` and tests `!counts` instead of `!*counts`).

Tests: `tests/test_mtypes.py` gains tests for each change (`test_op_rule_*`,
`test_lossless_operand_widening_is_a_conversion`, `test_c_operand_typing`,
`test_tyop_literal_literal_uses_c_conversion`, `test_writes_to_a_struct_passed_by_value_are_local_in_c_too`,
`test_opaque_statement_reads_only_what_its_text_names`, `test_fieldwise_identity_relation_is_the_struct_mapping`).

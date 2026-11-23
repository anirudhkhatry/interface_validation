# mtypes checker: changes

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

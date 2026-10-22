# impcheck: the clause terminator

A trusted LRAT proof checker (`c_src/lrat_check.{c,h}` plus the four headers it
includes). A translation bug that makes it accept a wrong proof is a soundness bug.
In C a clause is an `int*` ending in 0; in Rust it is a `Vec<i32>`, which knows its
length, so keeping the 0 is optional. One producer and three consumers are linked only
through the clause table, which RBench types as `Box<dyn Any>`.

## C conventions

| C (`lrat_check.c`) | fixes |
|---|---|
| `clause_init`: `calloc(nb_lits+1)`, `cls[nb_lits] = 0` (:45-50) | a clause ends with 0 |
| `add_axiomatic_clause`: `hash_table_insert(clause_table, id, cls)`; lenient duplicates accepted iff `clauses_equivalent` (:155-171) | the only path to the consumers |
| `check_clause` hint loop: `if (lit == 0) break` (:83-85) | consumer 1 reads to the 0 |
| `clauses_equivalent`: `left_cls[i] != 0` (:136-151) | consumer 2 reads to the 0 |
| `validate_sat`: `cls[i] != 0` (:264-268) | consumer 3 reads to the 0 |

`common/table_core.rs` holds the clause table and C-faithful consumers shared by all variants.

## Interfaces and adapters

| case | rule | verdict |
|---|---|---|
| `good_interfaces/keep_terminator.rs` | Vec = literals then 0, everywhere | **good**: all agree, for every input |
| `good_interfaces/drop_terminator_everywhere.rs` | Vec = literals only, everywhere; consumers use the length | **good under a precondition**: literals ≠ 0 (a C clause ends at its first 0) |
| `bad_interfaces/drop_terminator/` | producer drops the 0, consumers read to it | **bad**: consumers read past the end; an equivalent re-add panics where C accepts. **Good adapter** `push_zero` at the producer: fixes all three consumers. **Bad adapter** `overwrite_last`: no crash, but drops a literal, so {1,-2} and {1,-3} compare equal (silent soundness bug). **Bad adapter** `fix_one_consumer`: repairs clauses_equivalent, leaves the other two broken |

## CBMC results (`checks/`)

`impcheck_terminator.c` calls the real `clause_init` on an arbitrary clause (≤ 3
literals) and checks A5: the slice the producer's rule returns, after the adapter,
equals the slice the consumer's rule expects. Flags: `--unwind 6 --unwinding-assertions --no-malloc-may-fail`.

| flag | interface / adapter | result |
|---|---|---|
| `-DPLAN=0` | bad interface, identity | **fail** on the empty clause: `[]` vs `[0]` |
| `-DPLAN=1` | + `push_zero` (= keep terminator) | **pass** |
| `-DPLAN=2` | + `overwrite_last` | **fail** on one literal: `[0]` vs `[x, 0]` |
| `-DPLAN=3` | drop everywhere, literals ≠ 0 | **pass** |
| `-DPLAN=3 -DALLOW_ZERO_LITS` | drop everywhere, zeros allowed | **fail** on `[a, b, 0]` |

Each run takes under a second.

## Why it needs a global check

- Producer and consumers never call each other; the clause flows through an untyped
  table, so the call graph shows no edge between them.
- One producer, three consumers: fixing the consumer that crashed leaves two broken.
- The worst bad adapter never crashes; only a semantic check against C catches it.
- RBench has no test for any of these functions.

## Ensuring global consistency

1. Give the clause a type: `struct Clause(Vec<i32>)` with the rule documented, one
   constructor, and one accessor (`lits()`) for all consumers.
2. Type the table: `HashMap<u64, Clause>` instead of `Box<dyn Any>`, so the flow is
   visible to the compiler and to analysis.
3. Find consumers through data flow (insert → find), and check the rule on each.
4. Normalize at the producer.
5. State preconditions ("literals ≠ 0") and assert them where clauses enter.
6. Test semantics against C, including lenient duplicates, model validation, the
   empty clause and one-literal clauses.

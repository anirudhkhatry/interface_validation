# Global consistency examples from CRUST-bench

CRUST-bench fixes the Rust **types** of each project, not what the values **mean**.
When C is translated to Rust one function at a time, each function can pick its own
meaning, pass its own tests, and still break the program once composed. These three
projects show it on the real C, and show which checks catch it.

| project | convention left open | why per-function checking misses it |
|---|---|---|
| [`bigint/`](bigint/README.md) | digit order of `digits: Vec<u8>`; leading zeros | **fan-in**: from_str and from_int both feed add, and a `BigInt` does not record who made it. One bad interface has **no possible adapter** |
| [`CircularBuffer/`](CircularBuffer/README.md) | encoding of "empty" (C: offsets `SIZE_MAX`; RBench's fixed `new()`: offsets 0) | **protocol**: the convention lives in object state across `new / reset / push / pop` |
| [`impcheck/`](impcheck/README.md) | whether a clause `Vec<i32>` keeps C's trailing 0 | **heap flow, fan-out**: one producer, three consumers, linked only through a `Box<dyn Any>` table. One bad adapter is a silent soundness bug |

## Terms

- **Interface**: per function, the Rust signature plus an *input rule* α (which Rust
  argument represents a C input) and an *output rule* β (which Rust result represents
  C's result).
- **Flow**: a value made by a producer and used by a consumer, via a call, client
  code, object state, or the heap.
- **A5**: on a flow, the producer's β gives exactly what the consumer's α expects.
- **Check C**: some adapter on the flow can fix it. It fails when two C values the
  consumer must distinguish become the same Rust value.
- **Fan-in / fan-out**: many producers → one consumer / one producer → many consumers.
- **Adapter**: a conversion on a flow. Good = correct on every flow it touches.

## Layout

```
<project>/
  README.md
  c_src/                    CRUST-bench's C, verbatim, with its LICENSE
  rust_interface/
    given_crustbench/       CRUST-bench's Rust interface, verbatim
    good_interfaces/
    bad_interfaces/<case>/  interface.rs, good_adapter_*.rs, bad_adapter_*.rs
    common/                 shared Rust port of the C (if any)
  checks/                   CBMC harnesses on the real C
```

Each Rust file opens with **GOOD/BAD INTERFACE** or **GOOD/BAD ADAPTER**, why, the
evidence, and a run line. Tests named `local_*` check one function against its own
rule and pass even for bad interfaces; tests named `composed_*` / `adapter_*` check
the composed library against C and fail for every bad interface and adapter.

## Run

```
./run_all.sh rust     # Rust tests, seconds
./run_all.sh          # + all 14 CBMC checks, ~10 min, ~5 GB RAM (fan-in check)
```

Requires `rustc` and CBMC 6.7.0. Nothing outside this folder is read.

## Results

| project | bad / good interfaces | bad adapters rejected / good verified | witnesses on the real C |
|---|---|---|---|
| bigint | 3 / 1 | 2 (+ none possible for one case) / 2 | `"903"`; `"00000110"` vs `"0000000110"`; `"42"` vs 24 |
| CircularBuffer | 1 / 1 | 1 / 1 | `push 0; push 0; push 1` |
| impcheck | 1 / 2 | 2 / 1 | empty clause; one-literal clause; `[a, b, 0]` |

## Ensuring global consistency

- Write one rule per type and make every producer and consumer follow it.
- Let the type carry the rule: private fields, one constructor, newtypes
  (`MsbDigits`, `Clause`), `Option` for empty, typed tables instead of `Box<dyn Any>`.
- Check every flow, not every function: each producer → consumer pair, all producers
  of a type together (fan-in), all consumers of a producer (fan-out).
- For long-lived objects, check call sequences from every way the state is produced.
- Place adapters at the producer and verify them on every flow. If check C fails,
  change the representation.
- Test the composed library against C, including silent semantic errors.

## Provenance

`c_src/` and `rust_interface/given_crustbench/` are verbatim CRUST-bench (MIT). The
only modified C file is `CircularBuffer/checks/circular_buffer_charbuf.c`
(`void *buffer` → `char *buffer` so CBMC can index it).

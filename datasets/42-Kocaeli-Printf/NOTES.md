# 42-Kocaeli-Printf (CRUST-bench) — nothing in scope

Source: `c/ft_printf.c`, `c/ft_printf.h` (8 functions); prescribed interface
`rust_interface/ft_printf.rs`. No slice, no contracts.

**Why nothing is in scope** (front end run on the file without `format` / `ft_printf`):
| function | blocking construct |
|---|---|
| `ft_printf`, `format` | variadic (`...`, `va_list`, `va_arg(*args, int)`: pycparser parse error); RBench `format(args: &[Box<dyn Any>], c: char, ...)` |
| `writechar` | I/O: `write(1, &c, 1)` (`call to unknown function write`); its result *is* the return value; Rust `c: char` |
| `writestring` | string literal `"(null)"`, NUL-terminated scan; Rust `&str` |
| `writeint`, `writeuint`, `writehex`, `writepoint` | string literals (`DECIMAL`, `HEXALOW`, `"-2147483648"`, `"0x"`) and every path ends in `writechar` → `write`; `writepoint` casts `void *` to an integer, Rust `*const c_void` |

The only non-I/O effect is `(*len)++` per character; a contract would have to model the
bytes written to file descriptor 1 as an observation, which the tool does not support.

## Findings (by inspection)
* `writechar` increments `*len` even when `write` fails (returns -1); `ft_printf` then
  returns -1, so the count is never observed in that case.
* `writeuint` / `writehex` take `unsigned long` but `format` passes `va_arg(..., unsigned
  int)`; RBench uses `u64` — consistent with the C signatures.
* Tool gaps: variadic functions, I/O (`write`), string literals, Rust `char` / `&str` /
  `dyn Any`.

## CBMC back end (wave 3)

### Slice / functions
No slice: `migration.json` lists the real `c/ft_printf.h`, `c/ft_printf.c`, preceded by `c/cfront_shim.h`
(wave-3 addition; see its comment): (1) `#include <unistd.h>` — `ft_printf.c` calls `write` **without a
prototype** (gcc: "implicit declaration of function 'write'"); without it CBMC binds the call to its model
without passing the arguments and every harness is rejected; (2) for cfront only (`#ifndef __CPROVER__`),
`va_arg` / `va_start` / `va_end` macros so pycparser can parse `format` (not checked); (3) for CBMC only, the
**environment assumption** "write(2) to fd 1 succeeds and writes all bytes" as a body for `write`
(declared in `"assumptions"`). `"backend": "cbmc"`, `N = 2`. Selected (5 / 8 C functions, entry points
observing `ret` and `len`): `writechar`, `writestring`, `writeint`, `writeuint`, `writehex`. Not selected:
`ft_printf` (variadic; RBench has a macro), `format` (`va_list *`; Rust `&[Box<dyn Any>]`), `writepoint`
(Rust `*const c_void`: raw pointers are not expressible; the C prints the address).

### Prescribed interface normalisations
None to the signatures. `char c` → `char` by `c as char` (the byte; bytes ≥ 0x80 become U+0080..U+00FF);
`char *s` → `&str` by `CStr(s)` (a NULL `s`, printed by the C as "(null)", has no `&str`);
`int *len` → `&mut i32` (`*len`, `Post(*len)`), requires `0 <= *len <= 1000000` (the C increments it
without an overflow check); `unsigned long` → `u64`. The bytes written to fd 1 are **not** an observation
the tool supports: contracts and checks see only the result and the counter.

### Reference contracts (statuses)
With the write assumption: 111 obligations, 110 valid, 1 timeout, 0 counterexamples (1275 s incl. faults;
48 of them are E fan-in sites: the counter `len` flows between all callees inside `format`, `writeint`,
`writepoint`, …).
| function | status | note |
|---|---|---|
| `writechar` | validated | |
| `writeint`, `writeuint`, `writehex` | validated | digit loops (up to 10 / 20 / 16 iterations) cut by unwind `N + 3`; no proof (W2-proof: callee with loops / goto-instrument error `__CPROVER_malloc_is_new_array already has an initial value`) |
| `writestring` | inconclusive | D-cut `writestring@writeint`: CBMC out of memory (6000 MB) |

**Without the write assumption** (CBMC's own nondeterministic `write`; N = 3; 19.5 min) all 5 functions
were **falsified**: B "two source inputs collapse to the same target input but require different target
outputs" for every function (the result depends on `write`'s outcome, which is not an input of either
interface), and D-cut `writechar@writestring/writeint/writeuint/writehex` (the caller's later `write`
calls are not deterministic, which D-cut assumes). These are artefacts of an unmodelled environment, not
interface errors: the Rust functions do the same I/O.

### Faults (`reference/faults.json`)
| fault | verdict |
|---|---|
| `writeint` counter bound dropped (`requires ValidRegion(len, 1)` only) | REJECTED A (signed overflow of `(*len)++` at `INT_MAX`) |
| `writehex` case flag dropped (`alpha.c = 'x'`) | accepted — the digits' case is only visible in the bytes written, which are not observed |
| `writechar` counter read from the pre-state | REJECTED A (structural: `&mut` β must read `Post`) |

2/3 rejected.

### Findings
* C: `write` used without a prototype (implicit declaration; invalid C99) — found because CBMC
  refused the call.
* C: `(*len)++` is a signed overflow at `INT_MAX` (no check) — CBMC finds it when the domain allows it.
* C: `writechar` increments `*len` even when `write` fails (unchanged, by reading).
* Interface: `writehex`'s `c: char` only matters through the output bytes; the RBench interface has
  no way to return or observe the bytes (they go to stdout).

### Remaining blockers
* Output to a file descriptor is not an observation (the main effect of every function here).
* Nondeterministic library models (`write`) vs. the determinism of checks B / D-cut.
* Variadic functions / `va_list`, `*const c_void`, `&[Box<dyn Any>]`.
* Cost: the E fan-in sites of the shared `len` counter (48 harnesses) dominate the run time.

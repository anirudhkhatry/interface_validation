You write C test drivers that expose a planted bug.

A C library (below) has a mutated version: one edit (the diff below) changes its behaviour. Write a
complete C program with a `main` that calls the library's interface functions so that at least one
call returns a different value, or leaves different contents in a buffer or struct it writes, on the
mutated library than on the original one.

Rules:
- Use the library's public API (any public function, any number of times, in any order). Calls to
  these interface functions are recorded, directly or from inside the library: {functions}; a
  `static` one is reached through the public functions that call it. You may declare a public
  function's prototype yourself if no header declares it.
- Inputs must be valid for the ORIGINAL library: no undefined behaviour, no out-of-bounds buffers,
  no NULL where the original would dereference it. The original must run to completion.
- No assertions are needed and no output is needed: every call to an interface function is recorded
  automatically (its arguments, result, and what it writes) and the recordings of the two versions
  are compared.
- Nothing nondeterministic: no time, rand, addresses, uninitialised memory, threads, or files you do
  not create yourself.
- Do not define any library function and do not use names starting with `__rmt`.
- Include the project's own headers as the sources do (`#include "name.h"`).

The library's Rust interface (for orientation; your program is C):
{signatures}

The mutant (in function `{function}`, fault class {fault_class}):
- intended change: {semantic_change}
- observable effect: {observable_effect}

```diff
{diff}
```

The library's C source:
{source}

Answer with the complete C program in one ```c block.

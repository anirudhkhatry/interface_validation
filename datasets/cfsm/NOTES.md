# cfsm (CRUST-bench) — state-pattern finite-state machine — NOTHING CHECKABLE

Source: `c/c_fsm.c`, `c/c_fsm.h` (the `bin/` examples — mario, UnoBlink — and Unity tests are not
part of the RBench interface); prescribed interface: `rust_interface/cfsm.rs`.

**Slice**: none that the front end accepts (0 of 4 C functions). The attempt (all 4 functions,
verbatim, `"callbacks": "stateful"`, probe contracts) is kept in `attempt/`:
every check is `unsupported: struct field of type void*` (12 unsupported obligations).

**Why**: the whole library is one struct and four dispatchers.
```c
typedef struct cfsm_Ctx {
    cfsm_InstanceDataPtr    ctxPtr;    /* void*                        */
    cfsm_TransitionFunction onLeave;   /* void (*)(struct cfsm_Ctx *)  */
    cfsm_ProcessFunction    onProcess;
    cfsm_EventFunction      onEvent;   /* void (*)(struct cfsm_Ctx *, int) */
} cfsm_Ctx;
```
- `void*` struct field (`ctxPtr`) — rejected by the front end before any function is interpreted.
- Function-pointer *fields* that are NULL-checked and called (`if (0 != fsm->onProcess)
  fsm->onProcess(fsm);`): the callback model covers function-pointer *parameters* (pure or with
  a `void*` context), not callbacks stored in struct memory.
- The callbacks receive the FSM itself (a data pointer) and are expected to *write its fields*
  (an enter function installs `onLeave`/`onProcess`/`onEvent`): "passing data pointers to
  callbacks" is unsupported, and the stateful model assumes a callback writes only its context.
- `cfsm_init` assigns a compound literal `(cfsm_Ctx){instanceData, 0, 0, 0}` through a pointer
  (fine in itself) but its state is the `void*` and function pointers.

**Prescribed interface**: `struct CfsmCtx<T> { ctx_ptr: Option<Box<T>>, on_leave: Option<fn(Option<
Box<&mut CfsmCtx<T>>>)>, ... }` with methods `cfsm_init(&mut self, Option<Box<T>>)`,
`cfsm_transition(&mut self, Option<fn(...)>)`, `cfsm_process(&mut self)`, `cfsm_event(&mut self,
i32)`. Generic structs, `Option<fn(..)>` and `Box<&mut ..>` are outside the DSL.

## Findings
- Interface observation (unchecked): the RBench handler type `fn(Option<Box<&mut CfsmCtx<T>>>)`
  wraps a mutable borrow in a `Box` inside an `Option`; a handler that installs the next state's
  handlers needs `&mut CfsmCtx<T>` while `cfsm_transition(&mut self, ..)` holds `self` — workable,
  but `Option<Box<&mut _>>` adds an allocation and a NULL case the C never has (C always passes
  `fsm`). `cfsm_init` takes ownership of the instance data (`Option<Box<T>>`) where C stores a
  borrowed `void*`.
- Tool gaps: `void*` struct fields; function pointers stored in structs; callbacks receiving and
  mutating a struct pointer.

## CBMC back end (wave 3)

**Slice / functions.** No slice. Probe in `attempt_cbmc/` (`migration.json` with the real `../c/c_fsm.h`,
`../c/c_fsm.c`, `"backend": "cbmc"`, `N = 2`, `"functions": ["cfsm_init", "cfsm_event"]`); there is deliberately
**no** top-level `migration.json` / `reference/`, because no faithful reference contract can be written.
Run: `SEMADAPT_CBMC_MEM_MB=6000 PYTHONPATH=. python3 -c '...run_checks...' datasets/cfsm/attempt_cbmc` (or
`semadapt check datasets/cfsm/attempt_cbmc` after applying the proposal). The C now loads (cfront tolerates the
`void*` and function-pointer fields; earlier it rejected the struct), and CBMC parses all 4 functions.

**Prescribed interface normalisations.** `CfsmCtx<T>` is generic with `Option<fn(Option<Box<&mut CfsmCtx<T>>>)>`
handler fields. The DSL has no term for a function pointer (`NonNull(fsm.onLeave)` → "NonNull of non-pointer"),
so the probe keeps only `ctx_ptr` as a presence flag (`struct CfsmCtx { ctx_ptr: bool }`,
`instance_data: Option<u8>` from `NullOr(instanceData, 0)`). This is a probe, not a reference: it drops the
handlers, which are the whole state of the FSM.

**Results (probe).** 8 findings: 2 valid (type checks), 6 unsupported — every harness fails at input generation:
"CBMC harness: struct field x.fsm[0].ctxPtr of type void*" (then the three function-pointer fields would fail the
same way). Statuses: `cfsm_init`, `cfsm_event` inconclusive. `cfsm_transition` additionally takes a function
pointer parameter (`enterFunc`), which the harness does not generate either; `cfsm_process` has the same struct.

**Faults**: none (0 / 0): with every reference obligation unsupported, a fault could not be decided either.

**Findings**: none new. The interface observations of the earlier section stand (handler type
`Option<Box<&mut CfsmCtx<T>>>` adds a NULL case and an allocation C never has; `cfsm_init` takes ownership of the
instance data where C stores a borrowed `void*`).

**Remaining blockers (tool gaps)**: `void*` struct fields and function-pointer struct fields / parameters in the
CBMC input generation (`harness.fill_struct`, `make_inputs`); no DSL term for function pointers (identity or
presence); callbacks that receive and mutate the FSM struct; generic Rust structs.

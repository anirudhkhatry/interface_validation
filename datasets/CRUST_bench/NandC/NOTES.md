# NandC (CRUST-bench)

Source: CBench/NandC/nand.c; prescribed interface: RBench/NandC/src/interfaces/nand.rs.
Gates built from `nand`: `not`, `or`, `and`, `xor`, then one-bit adder/subtractor and 4-bit add/sub.

## Slice (migration.json, c/nand_core.c)
`nand, not, or, and, xor, add_bit, half_sub` — verbatim. 7 functions, 14 data-flow edges (nested calls such as
`nand(not(a), not(b))`), call depth 4 (`add_bit -> xor -> or -> not -> nand`).

| C | Rust (prescribed) | mapping |
|---|---|---|
| `bool f(bool a, ...)` | `fn f(a: bool, ...) -> bool` | `alpha.a = a != 0`, `beta.ret = Return != 0`, `requires a <= 1` (C `_Bool` holds 0/1) |
| `bool add_bit(..., bool *carry_result)` / `half_sub` | `carry_result: &mut bool` | `alpha = *carry_result != 0`, `beta.post = Post(*carry_result) != 0` |

## Excluded
* `sub_bit`, `add_u4`, `sub_u4`: pass the address of a local (`&b1`, `&carry`) -> `CUnsupported: address of local
  variable` (contracts for them are in `reference/contracts_full.json`, config in `migration_full.json`, slice file
  `c/nand_slice.c`; they parse but cannot be interpreted; still unsupported after the front-end extension 1299f13).
* `bll` (returns a string literal) and `print_add_bit` (printf) — strings / I/O.
* Rust-only items `check_add`, `check_sub` (test helpers, no C counterpart); `U4` alias written as `u8`.

## Validation (N = 2)
72 obligations, all **valid**; all 7 functions **certified**. All edges are identity edges (bool -> bool).

## Faults
| fault | verdict |
|---|---|
| `add_bit`: `alpha.carry = a != 0` (copy-paste) | rejected by B (`a=b=1`, carry 1 vs 0 give different sums) |
| `add_bit`: carry out-param from `Pre` | rejected by A4 (post-state correspondence) |
| `not`: polarity inverted | **accepted** (intent gap; edges into `nand` then need a negating adapter) |
| `half_sub`: operands swapped | **accepted** (intent gap) |
| `xor`: second operand dropped | rejected by B |

## Findings
No interface problems: the RBench signatures carry everything the C functions compute.
Unsupported construct encountered: address of a local variable.

## Update (main agent, after commit a870069)

* Address-of locals (`&carry`) is now supported, so the full slice is the default: `sub_bit`, `add_u4`,
  `sub_u4` are included (10 functions, 13 data-flow edges). Reference contracts: 87/87 obligations valid, all certified.
* The former `migration_full.json` / `contracts_full.json` became `migration.json` / `reference/contracts.json`.

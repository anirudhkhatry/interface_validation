# bigint: digit order and leading zeros

Arbitrary-precision integers stored as decimal digit arrays (`c_src/bigint.h`).
CRUST-bench fixes `struct BigInt { negative: bool, digits: Vec<u8> }` with `digits`
private, but not which end is most significant or whether leading zeros are kept.
About 25 functions make or read a `BigInt`.

## C conventions

| C (`bigint.h`) | fixes |
|---|---|
| `from_string`: `digits[i] = n[i] - '0'` (:133-135), `size = strlen(n)` (:127) | most significant first; leading zeros **kept** |
| `from_int`: `digits[size-i-1] = m % 10`, then `remove_leading_zeros` (:91-95) | most significant first; leading zeros stripped |
| `to_int`: `result = result*10 + digits[i]` (:101-104) | reads most significant first |
| `add`: reads `a.digits[a.size-i-1]` (:351-357) | most significant first in and out |
| `is_64_bit`: `size < 10` → true, `size == 10` → false (:34-51) | depends on the digit count, **including leading zeros** |

`checks/c_expected.txt` holds C's answers for every input the Rust tests use.

## Interfaces and adapters

| case | rule | verdict |
|---|---|---|
| `good_interfaces/msb_keep_zeros.rs` | everywhere: C's digit array exactly | **good**: all producers and consumers agree; nothing observable is lost |
| `bad_interfaces/mixed_digit_order/` | from_str MSB-first, add LSB-first | **bad**: "12" + "9" = 3. **Good adapter** `reverse` on the flow (lossless, so it exists) |
| `bad_interfaces/fanin_from_int_lsb/` | from_str MSB, from_int LSB, add MSB | **bad**: add cannot tell who made its input. **Bad adapter** reverse inside add (fixes from_int, breaks from_str). **Good adapter** reverse inside from_int |
| `bad_interfaces/strip_leading_zeros/` | from_str strips zeros, is_64_bit reads C's digits | **bad**: "1" and "0000000001" become equal; is_64_bit must differ. **No adapter can work**; keep the zeros |

## CBMC results (`checks/`, `--no-malloc-may-fail`)

| harness | check | result |
|---|---|---|
| `bigint_edge.c --unwind 5 --unwinding-assertions` | A5, from_str → add | **fail** on `"903"`: [9,0,3] vs expected [3,0,9] (0.6 s) |
| `bigint_edge.c … -DADAPTER_REVERSE` | adapter `reverse` | **pass**, all 1–3 digit strings (0.6 s) |
| `bigint_leading_zeros.c --unwind 12 --refine -DDIGMAX="'1'"` | check C, from_str → is_64_bit, zeros stripped | **fail**: `"00000110"` / `"0000000110"` → same Rust value, is_64_bit true / false (5 s) |
| `bigint_leading_zeros.c … -DKEEP_ZEROS` | zeros kept | **pass** (2 s) |
| `bigint_fanin.c --unwind 101 --object-bits 12` | fan-in, from_str MSB + from_int LSB → add | **fail**: `"42"` and 24 → same Rust value [4,2] (243 s) |
| `bigint_fanin.c … -DFROM_INT_MSB` | from_int MSB | **pass**, all 1–2 digit strings × from_int 1–99 (242 s) |

`-DDIGMAX="'1'"` restricts digits to 0/1; any witness found is still real.

## Why it needs a global check

- Every function follows its own rule; all `local_*` tests pass.
- No RBench test reads `digits`; a mix surfaces only end-to-end
  (`from_int(100) == from_str("100")`) and does not name the culprit.
- Per-edge checks are not enough: in the fan-in case each edge alone is fixable,
  but no single `add` serves both producers.
- Stripped zeros lose information before any adapter runs, so the interface itself must change.

## Ensuring global consistency

1. Document one rule on the struct ("`digits[0]` is most significant; leading zeros as
   in C") and have every function follow it.
2. Create every `BigInt` through one constructor (`from_msb_digits`), or encode the
   order in a newtype (`MsbDigits`), so all producers normalize in one place.
3. Check A5 and check C on every flow of a `BigInt`, and fan-in across all producers.
4. Place adapters at the producer; verify each against every flow it touches.
5. If check C fails, change the representation (keep zeros, or store the size).
6. Test mixed producers and round trips against C (`from_int(12).add(&from_str("9"))`).

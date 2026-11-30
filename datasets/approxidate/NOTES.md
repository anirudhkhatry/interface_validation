# approxidate (CRUST-bench) — date-field helpers of git's approxidate

Source: `CBench/approxidate/approxidate.c` (28 functions). Prescribed interface:
`RBench/approxidate/src/interfaces/approxidate.rs`.

## Slice (`slice/approxidate_slice.c`)
Verbatim: `struct atm`, `tm_to_time_t` (static const local table `mdays`), `is_date` (struct copy
`check = *tm`, address of the local struct), `nodate`, `date_pm`, `date_am`, `pending_number`
— 6 functions. Added because includes are stripped: `typedef long time_t;` and the nine POSIX
fields of libc's `struct tm` (`nodate` takes a `struct tm *`; its only caller passes
`(struct tm*)` of a `struct atm`, whose first nine fields have the same layout; glibc's
`tm_gmtoff` / `tm_zone` are omitted). No calls between the sliced functions (no edges).

## Excluded
* `match_string`, `skip_alpha`, `match_alpha`, `match_multi_number`, `match_digit`, `match_tz`,
  `match_object_header_date`, `parse_date_basic`, `approxidate_alpha`, `approxidate_digit`,
  `approxidate_str`, `approxidate`, `approxidate_relative`: NUL-terminated strings, `strtoul`
  with `char **end`, string tables; Rust side `&str` / `String`.
* `update_tm`, `date_now`, `date_yesterday`, `date_time`, `date_midnight`, `date_noon`,
  `date_tea`, `date_never`: libc `mktime` / `localtime_r` (time zone dependent).
* `sane_case`: no Rust counterpart (ctype macros).

## Prescribed interface
Used as is. `Atm` (10 fields, `tm_usec: i64` for C `long`) declared in `types`;
`tm_to_time_t(tm: &Atm) -> Option<i64>`; `is_date(..., now_tm: &Atm, now: i64, tm: &mut Atm) -> i32`;
`nodate(tm: &mut Atm) -> i32`; `date_pm/date_am(tm: &mut Atm, now: &mut Atm, num: &mut i32)`;
`pending_number(tm: &mut Atm, num: &i32)`.

## Idioms
`time_t` `-1` sentinel → `Option<i64>`, decided by the range checks (`Pre(tm.tm_year) < 70 || ...`),
not by `Return == -1` (a valid input such as 1970-01-00 23:59:59 also yields -1); struct pointer →
`&Atm` / `&mut Atm` with a struct literal over the fields and `Post(...)` for the out value;
libc `struct tm *` → `&mut Atm` with `tm_usec: 0` (not read).

## Reference contracts (N = 2)
28 obligations: 27 valid, **1 counterexample**. `tm_to_time_t`, `is_date`, `nodate`, `date_pm`,
`date_am` **certified**; `pending_number` **falsified** (kept: a real C problem, below).
`tm_to_time_t` needs `requires` bounds `|tm_sec|, |tm_min|, |tm_hour|, |tm_mday|, |tm_year| <= 100000`:
without them check A reports signed overflow in `tm->tm_min * 60` (natively confirmed by UBSan).

## Faults
| fault | verdict |
|---|---|
| `tm_to_time_t`: `tm_sec` dropped from alpha | rejected by B |
| `date_pm`: `num` from `Pre(*num)` | rejected by A (post-state correspondence) |
| `is_date`: result `tm_mon` from the pre-state | rejected by D |
| `is_date`: month passed 0-based (`month - 1`) | accepted (information-preserving, intent gap) |

## Findings
* **C UB (check A, natively confirmed):** `pending_number` computes `number - 1` with
  `number = INT_MIN` when `tm_mday >= 0` and `tm_mon < 0`. Reachable from the public API:
  `approxidate("1 2147483648", &tv)` — `strtoul` gives 2147483648, stored into `int` as INT_MIN —
  UBSan: `approxidate.c:857: signed integer overflow: -2147483648 - 1`.
* **Interface problem (not detectable by the checks):** every C call of `is_date` passes
  `now_tm = NULL` (lines 322–340), but the prescribed `now_tm: &Atm` cannot be NULL. The NULL path
  writes `tm_mon` / `tm_mday` into `tm` *before* the year check, so a failed `is_date` (return 0)
  still clobbers `tm`; the non-NULL path the Rust signature forces works on a copy. The reference
  contract therefore covers only the non-NULL domain (`ValidRegion(now_tm, 1)`); a Rust
  `Option<&Atm>` would be needed to carry the C behaviour.
* **Interface weakness accepted by D:** `pending_number(tm, num: &i32)` cannot reset the caller's
  counter, while the C writes `*num = 0`. D passes because the post-state of `*num` is always 0
  (a constant carries no information), so the Rust caller must reset `number` itself.
* Tool: libc `mktime` / `localtime_r` and strings out of the subset (22 of 28 functions).

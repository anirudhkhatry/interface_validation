# sensor — reading summary

Summarizes a sensor reading `{valid, value}` with a calibration `{offset, doubled}` and a history
buffer `(const int *hist, size_t n)`.
Functions: `clamp`, `mean` (loop, `long` accumulator), `checksum` (loop, unsigned wrap-around),
`reading_value` (flag + payload with a default), `calibrate`, entry `summarize`
(fixed Rust interface `fn summarize(r: Option<i32>, c: &Calib, hist: &[i32]) -> (bool, i32, u32)`).
Data flow in `summarize`: `mean -> clamp(v)`, `clamp -> reading_value(dflt)`,
`reading_value -> calibrate(value)`, `calibrate -> clamp(v)`.
Idioms: flag + payload -> `Option<i32>`, pointer + length -> `&[i32]`, struct by value -> `&Calib`, int flag -> `bool` field,
out-parameters -> tuple result, C unsigned wrap-around -> `wrapping_*`. Contains loops, so its
contracts can be validated (bounded) but not certified.

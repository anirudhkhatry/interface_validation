# inventory

Stock audit of one inventory item (`struct item {id, qty, price, category}` -> Rust `Item`).

- `clamp_qty` caps the quantity (struct by value in and out), `line_value` = qty * price
  (unsigned, wraps), `is_low` (int status -> `bool`), `discount` (status + out-parameter ->
  `Option<u32>`, frame condition on failure), `restock` (struct pointer -> `&mut Item`, wraps).
- Entry point `audit` (prescribed `fn audit(it: &Item, threshold: u32) -> (i32, u32)`):
  return code and the `value` out-parameter are observable.
- Data flow in `audit`: `clamp_qty` result -> `line_value`, `is_low`, `discount`; call depth
  `audit -> discount -> line_value`.
- Idioms: struct by value/pointer, unsigned wrap-around (`wrapping_*`), status -> bool,
  status + out-param -> Option.

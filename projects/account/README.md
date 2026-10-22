# account — bank withdrawal

Models a withdrawal from an account `{id, balance, limit, frozen}`.
Functions: `available` (balance + overdraft limit), `within` (amount in (0, cap]),
`can_withdraw` (not frozen and within available), `total_cost` (amount + fee),
`withdraw` (status + `*err` out-parameter, updates the account through a pointer),
entry `process` (fixed Rust interface `fn process(a: &mut Account, amount: i32) -> Result<i32, i32>`).
Data flow: `available() -> within(cap)` in `can_withdraw`, `total_cost() -> withdraw(amount)` in `process`.
Idioms: int flag -> `bool` field, int status -> `bool`, status + out-parameter -> `Result`,
struct pointer -> `&mut Account`, call depth 4 (process -> withdraw -> can_withdraw -> available/within).

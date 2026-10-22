// bug: `amount <= cap` translated as `amount < cap` (boundary)
// witness: within(5, 5): C returns 1
fn within(amount: i32, cap: i32) -> bool {
    amount > 0 && amount < cap
}

// bug: `<=` instead of `<` (an item exactly at the threshold is reported low)
// witness: is_low({id: 0, qty: 5, price: 0, category: 0}, 5) -> C returns 0 (false), Rust true
fn is_low(it: &Item, threshold: u32) -> bool {
    it.qty <= threshold
}

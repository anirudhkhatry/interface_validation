// bug: tests `id` instead of `category` for the discount eligibility
// witness: discount({id: 3, qty: 1, price: 10, category: 0}) -> C returns 0 (None), Rust Some(1)
fn discount(it: &Item) -> Option<u32> {
    if it.id == 3 {
        Some(line_value(it) / 10)
    } else {
        None
    }
}

// bug: plain `*` where C's unsigned multiplication wraps (debug Rust panics on overflow)
// witness: line_value({id: 0, qty: 65536, price: 65536, category: 0}) -> C returns 0, Rust panics
fn line_value(it: &Item) -> u32 {
    it.qty * it.price
}

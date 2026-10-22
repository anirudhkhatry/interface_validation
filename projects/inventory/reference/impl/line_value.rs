fn line_value(it: &Item) -> u32 {
    it.qty.wrapping_mul(it.price)
}

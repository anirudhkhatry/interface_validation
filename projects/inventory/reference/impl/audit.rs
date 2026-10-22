fn audit(it: &Item, threshold: u32) -> (i32, u32) {
    let c = clamp_qty(it, 1000);
    let value = line_value(&c);
    if is_low(&c, threshold) {
        return (-1, value);
    }
    match discount(&c) {
        Some(d) => (1, d),
        None => (0, value),
    }
}

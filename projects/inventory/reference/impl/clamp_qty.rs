fn clamp_qty(it: &Item, cap: u32) -> Item {
    let mut c = *it;
    if c.qty > cap {
        c.qty = cap;
    }
    c
}

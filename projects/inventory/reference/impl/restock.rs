fn restock(it: &mut Item, n: u32) {
    it.qty = it.qty.wrapping_add(n);
}

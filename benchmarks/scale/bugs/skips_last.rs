// Seeded migration bug: the last element is not scaled.
fn scale(a: &mut [u32], k: u32) {
    let n = a.len();
    for i in 0..n.saturating_sub(1) {
        a[i] = a[i].wrapping_mul(k);
    }
}

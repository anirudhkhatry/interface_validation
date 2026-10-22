fn scale(a: &mut [u32], k: u32) {
    for x in a.iter_mut() {
        *x = x.wrapping_mul(k);
    }
}

fn checksum(a: &[i32]) -> u32 {
    let mut h: u32 = 17;
    for &x in a {
        h = h.wrapping_mul(31).wrapping_add(x as u32);
    }
    h
}

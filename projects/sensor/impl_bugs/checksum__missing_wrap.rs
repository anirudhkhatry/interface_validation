// bug: unsigned C arithmetic translated with plain `*`/`+` (panics instead of wrapping)
// witness: checksum({-1}, 1): C returns 526
fn checksum(a: &[i32]) -> u32 {
    let mut h: u32 = 17;
    for &x in a {
        h = h * 31 + x as u32;
    }
    h
}

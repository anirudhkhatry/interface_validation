// Seeded migration bug: the upper bound accepts ':' (one past '9').
fn to_digit(c: u8) -> Result<i32, i32> {
    if c >= b'0' && c <= b':' {
        Ok((c - b'0') as i32)
    } else {
        Err(-1)
    }
}

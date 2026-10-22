// Seeded migration bug: clamps from above instead of from below.
fn clamp_lower(x: i32, bound: Option<i32>) -> i32 {
    match bound {
        Some(b) if x > b => b,
        _ => x,
    }
}

// Seeded migration bug: the limit is never applied.
fn clamp_upper(x: i32, limit: Option<i32>) -> i32 {
    match limit {
        Some(_) => x,
        None => x,
    }
}

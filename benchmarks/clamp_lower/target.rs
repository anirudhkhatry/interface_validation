fn clamp_lower(x: i32, bound: Option<i32>) -> i32 {
    match bound {
        Some(b) if x < b => b,
        _ => x,
    }
}

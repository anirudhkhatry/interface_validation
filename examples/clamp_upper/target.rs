fn clamp_upper(x: i32, limit: Option<i32>) -> i32 {
    match limit {
        Some(bound) => x.min(bound),
        None => x,
    }
}

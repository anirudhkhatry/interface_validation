fn reading_value(r: Option<i32>, dflt: i32) -> i32 {
    r.unwrap_or(dflt)
}

fn get_or(p: Option<&i32>, dflt: i32) -> i32 {
    match p {
        Some(v) => *v,
        None => dflt,
    }
}

// Seeded migration bug: always returns the default.
fn get_or(p: Option<&i32>, dflt: i32) -> i32 {
    let _ = p;
    dflt
}

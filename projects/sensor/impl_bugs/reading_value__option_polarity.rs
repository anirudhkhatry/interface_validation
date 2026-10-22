// bug: `r.valid ? r.value : dflt` translated with the arms swapped
// witness: reading_value({valid 1, value 5}, 0): C returns 5
fn reading_value(r: Option<i32>, dflt: i32) -> i32 {
    match r {
        Some(_) => dflt,
        None => r.unwrap_or(dflt),
    }
}

// bug: C accumulates in `long`; Rust sums in i32 (overflows)
// witness: mean({2147483647, 1}, 2): C returns 1073741824
fn mean(a: &[i32]) -> i32 {
    if a.is_empty() {
        return 0;
    }
    let s: i32 = a.iter().sum();
    s / a.len() as i32
}

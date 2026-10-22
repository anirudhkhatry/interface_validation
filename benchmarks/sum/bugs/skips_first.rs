// Seeded migration bug: the first element is skipped.
fn sum(a: &[i32]) -> i64 {
    a.iter().skip(1).map(|&x| x as i64).sum()
}

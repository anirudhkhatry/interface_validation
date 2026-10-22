// Seeded migration bug: the first element is never inspected.
fn contains(a: &[i32], t: i32) -> bool {
    a.iter().skip(1).any(|&x| x == t)
}

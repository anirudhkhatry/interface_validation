// Seeded migration bug: the last element is never inspected.
fn find_first(a: &[i32], target: i32) -> Option<usize> {
    a[..a.len().saturating_sub(1)].iter().position(|&x| x == target)
}

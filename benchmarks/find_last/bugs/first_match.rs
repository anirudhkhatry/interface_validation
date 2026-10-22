// Seeded migration bug: returns the first occurrence instead of the last.
fn find_last(a: &[i32], target: i32) -> Option<usize> {
    a.iter().position(|&x| x == target)
}

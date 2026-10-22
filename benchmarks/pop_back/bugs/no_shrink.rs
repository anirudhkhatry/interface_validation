// Seeded migration bug: returns the last element without removing it.
fn pop_back(a: &mut Vec<i32>) -> Option<i32> {
    a.last().copied()
}

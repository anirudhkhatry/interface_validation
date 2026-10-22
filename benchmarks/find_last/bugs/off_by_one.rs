// Seeded migration bug: reports a 1-based index.
fn find_last(a: &[i32], target: i32) -> Option<usize> {
    let mut r = None;
    for i in 0..a.len() {
        if a[i] == target {
            r = Some(i + 1);
        }
    }
    r
}

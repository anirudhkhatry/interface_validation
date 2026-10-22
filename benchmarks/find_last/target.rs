fn find_last(a: &[i32], target: i32) -> Option<usize> {
    let mut r = None;
    for i in 0..a.len() {
        if a[i] == target {
            r = Some(i);
        }
    }
    r
}

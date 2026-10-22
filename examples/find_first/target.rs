fn find_first(a: &[i32], target: i32) -> Option<usize> {
    a.iter().position(|&x| x == target)
}

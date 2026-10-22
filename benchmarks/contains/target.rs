fn contains(a: &[i32], t: i32) -> bool {
    a.iter().any(|&x| x == t)
}

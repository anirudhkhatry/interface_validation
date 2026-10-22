fn count_less(a: &[i32], t: i32) -> usize {
    a.iter().filter(|x| **x < t).count()
}

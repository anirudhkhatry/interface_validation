fn mean(a: &[i32]) -> i32 {
    if a.is_empty() {
        return 0;
    }
    let s: i64 = a.iter().map(|&x| x as i64).sum();
    (s / a.len() as i64) as i32
}

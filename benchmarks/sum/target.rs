fn sum(a: &[i32]) -> i64 {
    let mut s: i64 = 0;
    for x in a {
        s += *x as i64;
    }
    s
}

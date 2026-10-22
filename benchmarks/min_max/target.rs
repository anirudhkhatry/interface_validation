fn min_max(a: &[i32]) -> (i32, i32) {
    let mut lo = a[0];
    let mut hi = a[0];
    for &x in a.iter() {
        if x < lo {
            lo = x;
        }
        if x > hi {
            hi = x;
        }
    }
    (lo, hi)
}

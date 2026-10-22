use std::ops::Range;

fn sum_range(a: &[i32], r: Range<usize>) -> i64 {
    a[r].iter().map(|&x| x as i64).sum()
}

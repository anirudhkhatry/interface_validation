// Seeded migration bug: the element at hi - 1 is excluded.
use std::ops::Range;

fn sum_range(a: &[i32], r: Range<usize>) -> i64 {
    let s = &a[r];
    s.iter().take(s.len().saturating_sub(1)).map(|&x| x as i64).sum()
}

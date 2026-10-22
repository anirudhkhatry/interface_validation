// Seeded migration bug: the first element is left untouched.
fn apply(a: &mut [i32], mut f: impl FnMut(i32) -> i32) {
    for i in 1..a.len() {
        a[i] = f(a[i]);
    }
}

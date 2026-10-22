fn apply(a: &mut [i32], mut f: impl FnMut(i32) -> i32) {
    for x in a {
        *x = f(*x);
    }
}

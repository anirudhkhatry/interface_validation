fn classify(r: &Rect, p: &Point) -> (i32, i32) {
    let n = normalize(r);
    let perimeter = 2 * ((n.hi.x - n.lo.x) + (n.hi.y - n.lo.y));
    if !contains(&n, p) {
        return (-1, perimeter);
    }
    match quadrant(&n, p) {
        Some(q) => (q as i32, perimeter),
        None => (0, perimeter),
    }
}

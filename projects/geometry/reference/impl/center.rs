fn center(r: &Rect) -> Point {
    // Rust `/` truncates toward zero, like C
    Point { x: (r.lo.x + r.hi.x) / 2, y: (r.lo.y + r.hi.y) / 2 }
}

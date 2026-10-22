// bug: halves with `>> 1`, which rounds toward negative infinity where C's `/ 2` truncates toward zero
// witness: center({lo: {x: -3, y: 0}, hi: {x: 0, y: 0}}) -> C {x: -1, y: 0}, Rust {x: -2, y: 0}
fn center(r: &Rect) -> Point {
    Point { x: (r.lo.x + r.hi.x) >> 1, y: (r.lo.y + r.hi.y) >> 1 }
}

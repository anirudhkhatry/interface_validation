// bug: forgets to move the upper y coordinate
// witness: translate(&{lo: {0, 0}, hi: {0, 0}}, 0, 1) -> C r = {lo: {0, 1}, hi: {0, 1}}, Rust {lo: {0, 1}, hi: {0, 0}}
fn translate(r: &mut Rect, dx: i32, dy: i32) {
    r.lo.x += dx;
    r.hi.x += dx;
    r.lo.y += dy;
}

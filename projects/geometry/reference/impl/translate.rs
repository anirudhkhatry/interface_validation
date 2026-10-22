fn translate(r: &mut Rect, dx: i32, dy: i32) {
    r.lo.x += dx;
    r.hi.x += dx;
    r.lo.y += dy;
    r.hi.y += dy;
}

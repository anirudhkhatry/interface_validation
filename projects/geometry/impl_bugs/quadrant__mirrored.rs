// bug: lower-right and upper-left quadrant codes swapped (2 <-> 4)
// witness: quadrant({lo: {0, 0}, hi: {2, 2}}, {x: 2, y: 0}) -> C 4 (Some(4)), Rust Some(2)
fn quadrant(r: &Rect, p: &Point) -> Option<u8> {
    let c = center(r);
    if p.x == c.x || p.y == c.y {
        return None;
    }
    if p.x > c.x {
        if p.y > c.y { Some(1) } else { Some(2) }
    } else {
        if p.y > c.y { Some(4) } else { Some(3) }
    }
}

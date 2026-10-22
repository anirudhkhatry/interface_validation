fn quadrant(r: &Rect, p: &Point) -> Option<u8> {
    let c = center(r);
    if p.x == c.x || p.y == c.y {
        return None;
    }
    if p.x > c.x {
        if p.y > c.y { Some(1) } else { Some(4) }
    } else {
        if p.y > c.y { Some(2) } else { Some(3) }
    }
}

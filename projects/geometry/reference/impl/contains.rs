fn contains(r: &Rect, p: &Point) -> bool {
    r.lo.x <= p.x && p.x <= r.hi.x && r.lo.y <= p.y && p.y <= r.hi.y
}

fn normalize(r: &Rect) -> Rect {
    Rect {
        lo: Point { x: r.lo.x.min(r.hi.x), y: r.lo.y.min(r.hi.y) },
        hi: Point { x: r.lo.x.max(r.hi.x), y: r.lo.y.max(r.hi.y) },
    }
}

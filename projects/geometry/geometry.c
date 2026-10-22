/* Axis-aligned rectangles: normalisation, centre, quadrant of a point relative to the
 * centre, containment, translation through a struct pointer, and an entry point that
 * classifies a point and reports the perimeter. Coordinates are bounded by preconditions
 * so that no signed arithmetic overflows. */

struct point { int x; int y; };
struct rect { struct point lo; struct point hi; };

struct rect normalize(struct rect r) {
    struct rect n;
    n.lo.x = r.lo.x < r.hi.x ? r.lo.x : r.hi.x;
    n.hi.x = r.lo.x < r.hi.x ? r.hi.x : r.lo.x;
    n.lo.y = r.lo.y < r.hi.y ? r.lo.y : r.hi.y;
    n.hi.y = r.lo.y < r.hi.y ? r.hi.y : r.lo.y;
    return n;
}

//@ requires r.lo.x >= -1000 && r.lo.x <= 1000 && r.hi.x >= -1000 && r.hi.x <= 1000
//@ requires r.lo.y >= -1000 && r.lo.y <= 1000 && r.hi.y >= -1000 && r.hi.y <= 1000
struct point center(struct rect r) {
    struct point c;
    c.x = (r.lo.x + r.hi.x) / 2;      /* C division truncates toward zero */
    c.y = (r.lo.y + r.hi.y) / 2;
    return c;
}

/* 1..4 counter-clockwise starting upper right; 0 when p lies on an axis through the centre */
//@ requires r.lo.x >= -1000 && r.lo.x <= 1000 && r.hi.x >= -1000 && r.hi.x <= 1000
//@ requires r.lo.y >= -1000 && r.lo.y <= 1000 && r.hi.y >= -1000 && r.hi.y <= 1000
int quadrant(struct rect r, struct point p) {
    struct point c = center(r);
    if (p.x == c.x || p.y == c.y)
        return 0;
    if (p.x > c.x)
        return p.y > c.y ? 1 : 4;
    return p.y > c.y ? 2 : 3;
}

int contains(struct rect r, struct point p) {
    return r.lo.x <= p.x && p.x <= r.hi.x && r.lo.y <= p.y && p.y <= r.hi.y;
}

//@ requires valid(r, 1) && dx >= -1000 && dx <= 1000 && dy >= -1000 && dy <= 1000
//@ requires r->lo.x >= -1000 && r->lo.x <= 1000 && r->hi.x >= -1000 && r->hi.x <= 1000
//@ requires r->lo.y >= -1000 && r->lo.y <= 1000 && r->hi.y >= -1000 && r->hi.y <= 1000
void translate(struct rect *r, int dx, int dy) {
    r->lo.x += dx;
    r->hi.x += dx;
    r->lo.y += dy;
    r->hi.y += dy;
}

/* Entry point: -1 if p is outside r, otherwise its quadrant code; *perimeter is written. */
//@ requires valid(perimeter, 1)
//@ requires r.lo.x >= -1000 && r.lo.x <= 1000 && r.hi.x >= -1000 && r.hi.x <= 1000
//@ requires r.lo.y >= -1000 && r.lo.y <= 1000 && r.hi.y >= -1000 && r.hi.y <= 1000
int classify(struct rect r, struct point p, int *perimeter) {
    struct rect n = normalize(r);
    *perimeter = 2 * ((n.hi.x - n.lo.x) + (n.hi.y - n.lo.y));
    if (!contains(n, p))
        return -1;
    return quadrant(n, p);
}

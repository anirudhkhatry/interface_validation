typedef struct { int x; int y; } Point;

int iabs(int v) { return v < 0 ? -v : v; }

int norm1(const Point p) { return iabs(p.x) + iabs(p.y); }

int dist(Point q, int scale) {
    int d = norm1(q);
    int s = d * scale;
    return s;
}

int clamp_lower(int x, int has_bound, int bound) {
    if (has_bound && x < bound) {
        return bound;
    }
    return x;
}

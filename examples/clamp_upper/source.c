int clamp_upper(int x, int has_limit, int limit) {
    return has_limit && x > limit ? limit : x;
}

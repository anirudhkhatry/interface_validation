/* Sensor summary: a possibly-invalid reading (flag + payload), a calibration, and a history
 * buffer (pointer + length). Rust: Option<i32>, &Calib (flag -> bool), &[i32], wrapping u32 checksum. */
#include <stddef.h>

struct reading { int valid; int value; };
struct calib { int offset; int doubled; };   /* doubled: x2 gain stage enabled */

int clamp(int v, int lo, int hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}

//@ requires valid(a, n)
int mean(const int *a, size_t n) {
    long s = 0;
    for (size_t i = 0; i < n; i++)
        s += a[i];
    return n ? (int)(s / (long)n) : 0;
}

//@ requires valid(a, n)
unsigned checksum(const int *a, size_t n) {
    unsigned h = 17u;
    for (size_t i = 0; i < n; i++)
        h = h * 31u + (unsigned)a[i];
    return h;
}

int reading_value(struct reading r, int dflt) {
    return r.valid ? r.value : dflt;
}

//@ requires value >= -10000 && value <= 10000
//@ requires c.offset >= -1000 && c.offset <= 1000
int calibrate(int value, struct calib c) {
    return (c.doubled ? 2 * value : value) + c.offset;
}

//@ requires valid(hist, n) && valid(out, 1) && valid(sig, 1)
//@ requires r.value >= -10000 && r.value <= 10000
//@ requires c.offset >= -1000 && c.offset <= 1000
int summarize(struct reading r, struct calib c, const int *hist, size_t n, int *out, unsigned *sig) {
    int m = mean(hist, n);
    int level = clamp(m, -1000, 1000);
    int v = reading_value(r, level);
    int cal = calibrate(v, c);
    *out = clamp(cal, -1000, 1000);
    *sig = checksum(hist, n);
    return r.valid != 0;
}

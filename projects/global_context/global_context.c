/* The callee's target representation drops `b`, but the only call site passes the
 * constant 7 for it: a modular implementation can still be written (the caller knows
 * b == 7), yet the context-insensitive cut check rejects the scheme. */
struct pair { int a; int b; };

struct pair mk(int a, int b) {
    struct pair p;
    p.a = a;
    p.b = b;
    return p;
}

//@ requires valid(out, 1)
int run(int a, unsigned *out) {
    struct pair p = mk(a, 7);
    *out = (unsigned)p.a + (unsigned)p.b;
    return 0;
}

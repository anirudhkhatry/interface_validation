#include <stddef.h>
#include <stdint.h>
typedef struct { uint8_t data[4]; size_t len; } Bytes;
typedef struct { int head; int tail; } Ring;
int make(int x) { return x + 1; }
int use(int v) { return v * 2; }
void make_out(const uint8_t *src, size_t n, Bytes *out) { out->len = n; }
size_t len_of(Bytes b) { return b.len; }
size_t len_ptr(const Bytes *b) { return b->len; }
size_t field_use(size_t n) { return n; }
Bytes make_val(size_t n) { Bytes b; b.len = n; return b; }
void init(Ring *r) { r->head = 0; r->tail = 0; }
void push(Ring *r, int x) { r->tail = x; }
int pop(Ring *r) { return r->head; }
int other(int v) { return v; }
typedef struct { int a; int b; } Pair;

int c_ret(int x) { int v = make(x); return use(v); }                      /* make -> use (ret) */
int c_nested(int x) { return use(make(x)); }                               /* make -> use (ret) */
size_t c_out(const uint8_t *s, size_t n) { Bytes b; make_out(s, n, &b); return len_of(b) + len_ptr(&b) + field_use(b.len); }
size_t c_val(size_t n) { Bytes b = make_val(n); return len_ptr(&b) + field_use(b.len); }
int c_proto(int x) { Ring r; init(&r); push(&r, x); return pop(&r); }    /* init->push, push->pop; not init->pop */
int c_field(int x) { Pair p; p.a = make(x); p.b = 3; return use(p.a); }  /* make -> use via p.a */
int c_branch(int x, int c) { int v; if (c) v = make(x); else v = other(x); return use(v); }
int c_kill(int x) { int v = make(x); v = 5; return use(v); }               /* no flow */
int c_partial(const uint8_t *s, size_t n) { Bytes b; make_out(s, n, &b); b.len = 0; return (int)len_of(b); }  /* no flow */

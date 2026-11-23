"""C front-end extensions for real (CRUST-bench) code: preprocessing, typedefs/enums, switch,
builtins, mem* functions, file-scope constants/tables, local arrays, sizeof, ignored I/O."""
from pathlib import Path

import pytest
import z3

from semadapt.checker import Problem
from semadapt.cfront import CInt, CPtr, CUnsupported, make_c_inputs, parse_c, run_c
from semadapt.dsl import Adapter, Return, Var
from semadapt.engine import explore, run_concrete
from semadapt.rustfront import parse_rust
from semadapt.values import IntV, concretize


def run(_src, _fname, _N=8, **kw):
    """Run `_fname` concretely: ints for scalar params, lists for pointer-to-integer params."""
    prog = parse_c(_src)
    fn = prog[_fname]
    inp = make_c_inputs(fn, _N)
    eqs = []
    for name, t in fn.params:
        v, a = kw[name], inp.args[name]
        if isinstance(t, CInt):
            eqs.append(a.term == v)
        elif isinstance(t, CPtr) and isinstance(t.elem, CInt):
            eqs += [inp.regions[name].size == len(v), a.null == False]  # noqa: E712
            eqs += [z3.Select(inp.mem[name], i) == x for i, x in enumerate(v)]
    s = z3.Solver()
    s.add(eqs)
    assert s.check() == z3.sat
    m = s.model()
    out = run_concrete(lambda c: run_c(prog, inp, c), m).outcome

    def mem(name, n):
        t = dict(fn.params)[name]
        return [concretize(IntV(z3.Select(out.post[name], i), t.elem.bits, t.elem.signed), m) for i in range(n)]
    ret = concretize(out.value, m) if out.kind == "ret" else None
    return out, ret, mem


def prove(src, fname, prop, N=3, merge=True):
    """Symbolically: on every defined path, prop(inputs, outcome) holds (no counterexample)."""
    prog = parse_c(src)
    inp = make_c_inputs(prog[fname], N)
    paths = explore(lambda c: run_c(prog, inp, c), list(inp.bounds), loop_cap=N + 2, merge=merge)
    for p in paths:
        if p.outcome.kind != "ret":
            continue
        s = z3.Solver()
        s.add(*inp.bounds, p.cond, z3.Not(prop(inp, p.outcome)))
        assert s.check() == z3.unsat, f"counterexample: {s.model()}"
    return paths


# ------------------------------------------------------------------ 1


def test_preprocessing_strips_gnu_extensions_and_keeps_annotation_lines():
    src = """#pragma once
#include <stdint.h>
static inline __attribute__((always_inline)) int twice(int x) { return 2 * x; }
_Static_assert(sizeof(int) == 4, "int");
__extension__ typedef unsigned long long ull;
//@ requires valid(p, n)
__attribute__((nonnull(1)))
int sum(const int * __restrict p, int n) {
    int s = 0;
    for (int i = 0; i < n; i++) s += twice(p[i]) / 2;
    return s;
}
"""
    prog = parse_c(src)
    assert set(prog.functions) == {"twice", "sum"}
    assert len(prog["sum"].requires) == 1 and not prog["twice"].requires
    _, ret, _ = run(src, "sum", p=[1, 2, 3], n=3)
    assert ret == 6


# ------------------------------------------------------------------ 2


def test_typedefs_scalar_combinations_and_enums():
    src = """typedef unsigned int U4;
typedef enum { RED, GREEN = 5, BLUE } color;
enum mode { OFF = -1, ON = OFF + 2 };
int8_t f(int8_t a) { return a; }
u_int32_t g(u_int32_t a) { return a; }
unsigned long long h(long long a, short int b, unsigned short int c, long unsigned int d, signed char e) { return 0; }
U4 next_color(color c) { return c == RED ? GREEN : (c == GREEN ? BLUE : RED); }
int on(void) { return ON; }
"""
    prog = parse_c(src)
    assert prog["f"].ret == CInt(8, True) and prog["g"].ret == CInt(32, False)
    assert [t for _, t in prog["h"].params] == [CInt(64, True), CInt(16, True), CInt(16, False),
                                                CInt(64, False), CInt(8, True)]
    assert prog.enums == {"RED": 0, "GREEN": 5, "BLUE": 6, "OFF": -1, "ON": 1}
    assert run(src, "next_color", c=5)[1] == 6
    assert run(src, "on")[1] == 1


# ------------------------------------------------------------------ 3

SWITCH_C = """enum { A = 1, B = 2 };
int classify(int x) {
    int r = 0;
    switch (x) {
    case 0: r = 10; break;
    case A:
    case B: r = 20;         /* fall through */
    case 7: r = r + 1; break;
    default: r = 30;
    }
    return r;
}
"""


@pytest.mark.parametrize("x,want", [(0, 10), (1, 21), (2, 21), (7, 1), (5, 30), (-3, 30)])
def test_switch_concrete(x, want):
    assert run(SWITCH_C, "classify", x=x)[1] == want


def test_switch_symbolic_against_rust():
    rust_ok = "fn classify(x: i32) -> i32 { match x { 0 => 10, 1 | 2 => 21, 7 => 1, _ => 30 } }"
    rust_bad = "fn classify(x: i32) -> i32 { match x { 0 => 10, 1 => 21, 7 => 1, _ => 30 } }"
    m = Adapter([], {"x": Var("x")}, Return())
    ok = Problem(parse_c(SWITCH_C), "classify", parse_rust(rust_ok)).check(m)
    assert ok.ok, ok.cex
    bad = Problem(parse_c(SWITCH_C), "classify", parse_rust(rust_bad)).check(m)
    assert not bad.ok and bad.cex.details["C inputs"]["x"] == 2


def test_switch_inside_merged_if_keeps_break_local():
    src = """int f(int c, int x) {
    int r = 0;
    if (c) { switch (x) { case 1: r = 5; break; default: r = 6; } } else { r = 7; }
    return r;
}"""
    bv = lambda k: z3.BitVecVal(k, 32)
    prove(src, "f", lambda inp, o: o.value.term == z3.If(inp.args["c"].term != 0,
                                                       z3.If(inp.args["x"].term == 1, bv(5), bv(6)), bv(7)))


# ------------------------------------------------------------------ 4


def test_bit_builtins():
    src = """int par(unsigned x) { return __builtin_parity(x); }
int pop(unsigned long long x) { return __builtin_popcountll(x); }
int lz(unsigned x) { return __builtin_clz(x); }
int tz(unsigned long x) { return __builtin_ctzl(x); }
long ex(long x) { return __builtin_expect(x, 0) + labs(-x); }
"""
    assert run(src, "par", x=0b1011)[1] == 1 and run(src, "par", x=0b11)[1] == 0
    assert run(src, "pop", x=(1 << 40) | 0b111)[1] == 4
    assert run(src, "lz", x=1)[1] == 31 and run(src, "lz", x=0x00F00000)[1] == 8
    assert run(src, "tz", x=1 << 37)[1] == 37 and run(src, "tz", x=0b1100)[1] == 2
    assert run(src, "lz", x=0)[0].kind == "ub"
    assert run(src, "ex", x=-5)[1] == 0
    prove(src, "pop", lambda inp, o: z3.And(o.value.term >= 0, o.value.term <= 64))


# ------------------------------------------------------------------ 5

MEM_C = """//@ requires valid(dst, n) && valid(src, n)
void copy(uint8_t *dst, const uint8_t *src, size_t n) { memcpy(dst, src, n); }
//@ requires valid(a, 4) && valid(b, 4)
void copy_ints(int *a, const int *b) { memcpy(a, b, 2 * sizeof(int)); }
void clear(int *a, size_t k) { memset(a, 0, k * sizeof(int)); }
int same(const uint8_t *a, const uint8_t *b, size_t n) { return memcmp(a, b, n); }
"""


def test_memcpy_memset_memcmp():
    out, _, mem = run(MEM_C, "copy", dst=[0, 0, 0], src=[7, 8, 9], n=3)
    assert mem("dst", 3) == [7, 8, 9]
    out, _, mem = run(MEM_C, "copy_ints", a=[1, 2, 3, 4], b=[5, 6, 7, 8])
    assert mem("a", 4) == [5, 6, 3, 4]
    out, _, mem = run(MEM_C, "clear", a=[1, 2, 3], k=2)
    assert mem("a", 3) == [0, 0, 3]
    assert run(MEM_C, "clear", a=[1, 2], k=3)[0].kind == "ub"            # out of bounds
    assert run(MEM_C, "same", a=[1, 2, 3], b=[1, 2, 3], n=3)[1] == 0
    assert run(MEM_C, "same", a=[1, 5, 3], b=[1, 2, 9], n=3)[1] == 1
    assert run(MEM_C, "same", a=[1, 2, 3], b=[1, 2, 9], n=3)[1] == -1


def test_memcpy_symbolic_length():
    def prop(inp, o):
        d, s, n = o.post["dst"], inp.mem["src"], inp.args["n"].term
        return z3.And([z3.Implies(z3.ULT(z3.BitVecVal(i, 64), n), d[i] == s[i]) for i in range(3)])
    prove(MEM_C, "copy", prop)


# ------------------------------------------------------------------ 6

TABLE_C = """static const int SCALE = 3;
static const unsigned char LUT[] = { 0, 1, 1, 2, 1, 2, 2, 3 };
static const char HEX[] = "0123456789abcdef";
static const int SPARSE[6] = { [4] = 9 };
int counter = 0;
int bits3(unsigned x) { return LUT[x & 7] * SCALE; }
int hexdigit(int v) { return HEX[v & 15]; }
int sizes(void) { return sizeof(LUT) + sizeof(HEX) + sizeof(SPARSE) + SPARSE[4]; }
void poke(void) { ((unsigned char *)LUT)[0] = 1; }
int bump(void) { return ++counter; }
"""


def test_file_scope_constants_and_tables():
    assert run(TABLE_C, "bits3", x=0b1101)[1] == 6
    assert run(TABLE_C, "hexdigit", v=11)[1] == ord("b")
    assert run(TABLE_C, "sizes")[1] == 8 + 17 + 24 + 9
    assert run(TABLE_C, "poke")[0].kind == "ub"
    with pytest.raises(CUnsupported, match="mutable global variable `counter`"):
        run(TABLE_C, "bump")
    prove(TABLE_C, "bits3", lambda inp, o: z3.And(o.value.term >= 0, o.value.term <= 9))


# ------------------------------------------------------------------ 7

LOCAL_C = """struct pt { int x; int y; };
static int total(const int *a, int n) { int s = 0; for (int i = 0; i < n; i++) s += a[i]; return s; }
int arrays(int k) {
    int buf[4] = { 1, 2 };
    int tmp[3];
    for (int i = 0; i < 3; i++) tmp[i] = k + i;
    int *q = &buf[1];
    *q += 10;
    struct pt pts[2] = { { 1, 2 }, { .y = 7 } };
    return total(buf, 4) + total(tmp, 3) + pts[1].y + (int)(sizeof(buf) / sizeof(buf[0])) + (int)sizeof(q);
}
int oob(int i) { int b[2] = {0, 0}; return b[i]; }
"""


def test_local_arrays():
    # buf = {1, 12, 0, 0} -> 13; tmp = k..k+2 -> 3k+3; pts[1].y = 7; 4 elements; sizeof(q) = 8
    assert run(LOCAL_C, "arrays", k=5)[1] == 13 + 18 + 7 + 4 + 8
    assert run(LOCAL_C, "oob", i=1)[1] == 0
    assert run(LOCAL_C, "oob", i=2)[0].kind == "ub"
    prove(LOCAL_C, "arrays", lambda inp, o: o.value.term == 3 * inp.args["k"].term + 35)


# ------------------------------------------------------------------ 8


def test_io_is_ignored_and_unsupported_functions_are_reported():
    src = """#include <stdio.h>
#include <assert.h>
int loud(int x) { printf("x = %d\\n", x++); fprintf(stderr, "%d", x); assert(x > 0); putchar('a'); return x; }
double area(double r) { return 3.14 * r * r; }
int uses_float(int x) { return (int)area(x); }
int vararg(int n, ...) { return n; }
"""
    prog = parse_c(src)
    assert run(src, "loud", x=4)[1] == 5
    assert "area" in prog.unsupported and "vararg" in prog.unsupported
    with pytest.raises(CUnsupported, match="outside the supported subset"):
        run(src, "uses_float", x=1)


# ------------------------------------------------------------------ real code

CBENCH = Path("/nas/CRUST-bench-COLM/CRUST-bench/datasets/CBench")


@pytest.mark.skipif(not CBENCH.exists(), reason="CRUST-bench not available")
def test_crust_bench_fast_hamming_parses_and_runs():
    d = CBENCH / "FastHamming" / "src"
    src = (d / "fast_hamming.h").read_text() + "\n" + (d / "fast_hamming.c").read_text()
    prog = parse_c(src)
    assert {"hecc_encode", "hecc_decode"} <= set(prog.functions)
    assert "log2uint8" in prog.functions or "log2uint8" not in src


def test_lazy_typedefs_opaque_and_self_referential_structs():
    src = """typedef struct buf *Buf;            /* struct defined later */
typedef struct node { int v; struct node *next; } node_t;
typedef struct handle handle_t;            /* never defined: opaque */
typedef uint_least16_t u16;
struct buf { int len; int cap; };
int room(Buf b) { return b->cap - b->len; }
int value(node_t n) { return n.v; }
int is_null(handle_t *h) { return h == NULL; }
u16 id16(u16 x) { return x; }
"""
    prog = parse_c(src)
    assert {"room", "value", "is_null", "id16"} <= set(prog.functions)
    assert prog["room"].params[0][1].elem.name == "buf"
    assert prog["id16"].ret == CInt(16, False)
    assert run(src, "is_null", h=0)[1] == 1


def _native(src: str, call: str, tmp_path) -> str:
    import subprocess
    (tmp_path / "x.c").write_text(src + f'\n#include <stdio.h>\nint main(void) {{ printf("%llu", (unsigned long long)({call})); return 0; }}\n')
    subprocess.run(["gcc", "-O0", "-o", str(tmp_path / "x"), str(tmp_path / "x.c")], check=True)
    return subprocess.run([str(tmp_path / "x")], capture_output=True, text=True).stdout


@pytest.mark.skipif(not CBENCH.exists(), reason="CRUST-bench not available")
def test_crust_bench_morton_matches_native(tmp_path):
    d = CBENCH / "morton"
    src = (d / "morton.c").read_text().replace('#include "morton.h"', (d / "morton.h").read_text())
    for hi, lo in [(0b1100, 0b0011), (0xFFFFFFFF, 0), (123456, 654321)]:
        want = int(_native(src, f"morton({hi}u, {lo}u)", tmp_path))
        assert run(src, "morton", hi=hi, lo=lo)[1] == want


@pytest.mark.skipif(not CBENCH.exists(), reason="CRUST-bench not available")
def test_crust_bench_murmurhash_type_punning_is_reported(tmp_path):
    d = CBENCH / "murmurhash_c"
    src = (d / "murmurhash.c").read_text().replace('#include "murmurhash.h"', (d / "murmurhash.h").read_text())
    # murmurhash reads its byte key as `const uint32_t *` chunks: type punning is reported
    # precisely instead of being mis-modelled
    with pytest.raises(CUnsupported, match="type punning"):
        run(src, "murmurhash", _N=8, key=[1, 2, 3, 4, 5], len=5, seed=7)


def test_address_of_local_variable_and_binary_literals():
    from semadapt.cfront import parse_c, make_c_inputs, run_c, _parse_int_const
    from semadapt.engine import explore
    import z3
    assert _parse_int_const("0b1010")[0] == 10 and _parse_int_const("0xFFFFFFFF")[1].signed is False
    src = """
    static int add_bit(int a, int b, int *carry) { *carry = a & b; return a ^ b; }
    int add2(int a, int b) {
        int c1;
        int c2;
        int s0 = add_bit(a & 1, b & 1, &c1);
        int s1 = add_bit((a >> 1) & 1, (b >> 1) & 1, &c2);
        c1 = c1 + 0;                              /* the promoted variable stays readable/writable */
        return s0 | ((s1 ^ c1) << 1) | (c2 << 2) | (0b100 & 0);
    }
    """
    prog = parse_c(src)
    inp = make_c_inputs(prog["add2"], 2)
    paths = explore(lambda c: run_c(prog, inp, c), [], loop_cap=4)
    assert all(p.outcome.kind == "ret" for p in paths)
    a, b = inp.args["a"].term, inp.args["b"].term
    expected = None
    for p in paths:
        s = z3.Solver()
        # concrete check: a=1, b=1 -> bit0 0 carry 1; bit1 (0^0)^1 = 1 -> 0b10 = 2
        s.add(p.cond, a == 1, b == 1, p.outcome.value.term != 2)
        assert s.check() == z3.unsat


def test_never_written_globals_are_constants():
    from semadapt.cfront import parse_c
    p = parse_c("""static unsigned char t[] = {1, 2, 3};
static int counter = 0;
static int w[2] = {5, 6};
static int k = 7;
int get(int i) { return t[i & 1] + k; }
int bump(void) { counter++; return counter; }
void poke(void) { w[0] = 1; }""")
    assert set(p.tables) == {"t"} and set(p.mutable_globals) == {"counter", "w"}


# ------------------------------------------- M5: pointers inside structs, heap blocks


def _kinds(src, fname, N=3):
    prog = parse_c(src)
    inp = make_c_inputs(prog[fname], N)
    paths = explore(lambda c: run_c(prog, inp, c), list(inp.bounds), loop_cap=N + 2, merge=True)
    return prog, inp, paths


BYTES_SRC = """
typedef struct { uint8_t *data; size_t len; } Bytes;
Bytes make(const uint8_t *src, size_t n) {
    Bytes b = { malloc(n), n };
    for (size_t i = 0; i < n; ++i) b.data[i] = src[i];
    return b;
}
uint32_t total(Bytes b) { uint32_t t = 0; for (size_t i = 0; i < b.len; ++i) t += b.data[i]; return t; }
uint32_t roundtrip(const uint8_t *src, size_t n) { Bytes b = make(src, n); return total(b); }
"""


def test_struct_parameter_with_a_pointer_field_gets_its_own_region():
    _, inp, paths = _kinds(BYTES_SRC, "total")
    b = inp.args["b"]
    assert b.fields["data"].region == "b.data" and "b.data" in inp.mem
    assert inp.regions["b.data"].size.eq(z3.BitVec("b.data!size", 64))
    # reading past the region's size (b.len larger than the allocation) is undefined
    assert {p.outcome.msg for p in paths if p.outcome.kind == "ub"} >= {"out-of-bounds read of b.data", "NULL read"}


def test_malloc_block_is_returned_inside_a_struct_and_read_by_the_caller():
    def prop(inp, out):
        src = inp.mem["src"]
        return out.value.term == sum(z3.ZeroExt(24, z3.Select(src, i)) for i in range(2))
    prog = parse_c(BYTES_SRC)
    inp = make_c_inputs(prog["roundtrip"], 3)
    paths = explore(lambda c: run_c(prog, inp, c), list(inp.bounds), loop_cap=5, merge=True)
    rets = [p for p in paths if p.outcome.kind == "ret"]
    assert rets and all("heap" not in p.outcome.msg for p in paths)     # only reads of src can fail
    two = [p for p in rets if z3.Solver().check(p.cond, inp.args["n"].term == 2) == z3.sat]
    s = z3.Solver()
    s.add(two[0].cond, inp.args["n"].term == 2, z3.Not(prop(inp, two[0].outcome)))
    assert s.check() == z3.unsat
    out = rets[0].outcome
    assert "heap#1" in out.regions and out.regions["heap#1"].param == "heap#1"


def test_heap_blocks_calloc_zero_free_and_undefined_uses():
    src = """
    int zero(size_t n) { int *p = calloc(n, sizeof(int)); int r = n ? p[n - 1] : 0; free(p); return r; }
    int uaf(void) { int *p = malloc(4); *p = 1; free(p); return *p; }
    int dbl(void) { char *p = malloc(1); free(p); free(p); return 0; }
    int oob(void) { short *p = malloc(4); p[2] = 1; return 0; }
    int nul(void) { free(NULL); return 3; }
    int stack(void) { int x[2]; free(x); return 0; }
    """
    _, inp, paths = _kinds(src, "zero")
    assert {p.outcome.msg for p in paths if p.outcome.kind == "ub"} == {"calloc size overflows size_t (the allocation fails)"}
    rets = [p for p in paths if p.outcome.kind == "ret"]
    assert rets and z3.Solver().check(z3.Or([z3.And(p.cond, p.outcome.value.term != 0) for p in rets])) == z3.unsat
    for f, msg in (("uaf", "after free"), ("dbl", "double free"), ("oob", "out-of-bounds write"),
                   ("stack", "not allocated by malloc")):
        _, _, paths = _kinds(src, f)
        assert [p.outcome.kind for p in paths] == ["ub"] and msg in paths[0].outcome.msg, (f, paths[0].outcome.msg)
    _, _, paths = _kinds(src, "nul")
    assert [p.outcome.kind for p in paths] == ["ret"]


def test_heap_type_punning_and_unsupported_pointer_fields_are_reported():
    src = """
    typedef struct { int *p; } Box;
    typedef struct { int **pp; } Box2;
    int pun(void) { void *v = malloc(8); int *a = v; char *c = v; a[0] = 1; return c[0]; }
    int second(Box *b) { return b[1].p[0]; }
    int deep(Box2 *b) { return 0; }
    void retarget(Box *b, int *q) { b->p = q; }
    """
    with pytest.raises(CUnsupported, match="type punning"):
        _kinds(src, "pun")
    with pytest.raises(CUnsupported, match="other than the first"):
        _kinds(src, "second")                       # only the first struct's pointer fields are modelled
    with pytest.raises(CUnsupported, match="struct field"):
        make_c_inputs(parse_c(src)["deep"], 3)
    with pytest.raises(CUnsupported, match="another block into input field"):
        _kinds(src, "retarget")


POLY_SRC = """
#include <string.h>
typedef struct { int64_t *coeffs; size_t size; } Poly;
int64_t coef_sum(const Poly *p) {
    if (!p || p->size == 0) return 0;
    int64_t s = 0;
    for (size_t i = 0; i < p->size; ++i) s += p->coeffs[i];
    return s;
}
int set_zero(const Poly *p) { memset(p->coeffs, 0, p->size * sizeof(int64_t)); return 0; }
int64_t zero_then_sum(const Poly *p) { set_zero(p); return coef_sum(p); }
int local(void) { int64_t buf[2] = {3, 4}; Poly q; q.coeffs = buf; q.size = 2; return (int)coef_sum(&q); }
int on_heap(void) {
    Poly *q = malloc(sizeof(Poly));
    q->size = 2; q->coeffs = calloc(2, sizeof(int64_t)); q->coeffs[1] = 5;
    int r = (int)coef_sum(q);
    free(q->coeffs); free(q);
    return r;
}
"""


def test_pointer_fields_in_struct_memory():
    """`Poly *p` with `int64_t *coeffs`: the field's cells (`p.coeffs`) hold the pointer, the block it
    points to is `p->coeffs`; local and heap structs may point their fields anywhere."""
    prog, inp, paths = _kinds(POLY_SRC, "coef_sum")
    assert {"p.coeffs", "p.size", "p->coeffs"} <= set(inp.regions) and "p.coeffs!null" in inp.mem
    assert any(p.outcome.msg == "out-of-bounds read of p->coeffs" for p in paths)
    for f, want in (("local", 7), ("on_heap", 5)):
        _, _, paths = _kinds(POLY_SRC, f)
        assert [p.outcome.kind for p in paths] == ["ret"]
        assert z3.simplify(paths[0].outcome.value.term).as_long() == want


CONTRACTS = {"types": "", "functions": {
    "coef_sum": {"target": "fn coef_sum(p: &[i64]) -> i64",
                 "requires": ["ValidRegion(p, 1)", "ValidRegion(p.coeffs, p.size)", "p.size <= 1"],
                 "alpha": {"p": "Slice(p.coeffs, p.size)"}, "beta_ret": "Return"},
    "set_zero": {"target": "fn set_zero(p: &mut [i64]) -> i32",
                 "requires": ["ValidRegion(p, 1)", "ValidRegion(p.coeffs, p.size)"],
                 "alpha": {"p": "SliceMut(p.coeffs, p.size)"}, "beta_ret": "Return",
                 "beta_post": {"p": "Post(SliceMut(p.coeffs, p.size))"}, "obligations": ["Frame(*p)"]},
    "zero_then_sum": {"target": "fn zero_then_sum(p: &mut [i64]) -> i64",
                      "requires": ["ValidRegion(p, 1)", "ValidRegion(p.coeffs, p.size)", "p.size <= 1"],
                      "alpha": {"p": "SliceMut(p.coeffs, p.size)"}, "beta_ret": "Return",
                      "beta_post": {"p": "Post(SliceMut(p.coeffs, p.size))"}},
    "local": {"target": "fn local() -> i32", "alpha": {}, "beta_ret": "Return", "obligations": ["Return == 7"]},
    "on_heap": {"target": "fn on_heap() -> i32", "alpha": {}, "beta_ret": "Return", "obligations": ["Return == 5"]}}}


@pytest.mark.parametrize("hide_write", [False, True])
def test_checks_over_pointer_fields_in_struct_memory(tmp_path, hide_write):
    """set_zero writes through `p->coeffs` although p is `const Poly *`: an interface taking the
    coefficients as `&[i64]` drops that effect, and the caller observes it (check D, cut)."""
    import copy
    import json
    from semadapt.checks import run_checks
    from semadapt.interface import apply_proposal, init_state
    from semadapt.project import load_project
    (tmp_path / "poly.c").write_text(POLY_SRC)
    (tmp_path / "migration.json").write_text(json.dumps({
        "name": "poly", "entry_points": ["zero_then_sum"], "observations": {"zero_then_sum": ["ret", "p"]}, "N": 2}))
    c = copy.deepcopy(CONTRACTS)
    if hide_write:
        f = c["functions"]["set_zero"]
        f["target"], f["alpha"]["p"] = "fn set_zero(p: &[i64]) -> i32", "Slice(p.coeffs, p.size)"
        del f["beta_post"]
    p = load_project(tmp_path)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(c), "test") == []
    fs = {(f.check, f.subject): f for f in run_checks(p, st)}
    assert fs[("A", "set_zero")].ok and fs[("A", "local")].ok and fs[("A", "on_heap")].ok
    cut = fs[("D", "set_zero@zero_then_sum")]
    assert cut.ok != hide_write, str(cut)
    assert st.functions["local"].mapping_status == "certified"


def test_allocation_inside_a_loop_is_not_summarized():
    from semadapt import summaries
    from semadapt.dsl import Adapter, Unit
    src = """int f(size_t n) { int s = 0; for (size_t i = 0; i < n; ++i) { int *p = malloc(4); *p = 1; s += *p; } return s; }"""
    r = summaries.prove(parse_c(src), "f", Adapter(domain=[], alpha={}, gamma_ret=Return()))
    assert not r.proved and "allocated inside a loop" in r.reason

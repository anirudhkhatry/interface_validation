"""`parse_c(..., lenient=True)`: the front end used by the migration-type checker (semadapt/mtypes).
The default (strict) mode must be unchanged; see also test_cfront_ext.py."""
import pytest

from semadapt.cfront import CUnsupported, parse_c
from semadapt.types import C_INT, CFloat, CInt, COpaque, CPtr, CRecStruct, CStruct, CUnion, CVoid


FLOATS = """
double scale(double x, float k) { return x * k; }
long double big(void) { return 1.0L; }
static const double PI = 3.14159;
int round_it(double d) { return (int)d; }
"""


def test_floats_skipped_by_default():
    p = parse_c(FLOATS)
    assert set(p.unsupported) == {"scale", "big", "round_it"}
    assert "type double" in p.unsupported["scale"]


def test_floats_lenient():
    p = parse_c(FLOATS, lenient=True)
    assert not p.unsupported
    assert p["scale"].params == [("x", CFloat(64)), ("k", CFloat(32))]
    assert p["scale"].ret == CFloat(64)
    assert p["big"].ret == CFloat(80)
    assert p["round_it"].ret == C_INT
    assert "PI" not in p.consts          # not an integer constant


UNIONS = """
typedef union { int i; float f; } Num;
union tagged { long l; char c[8]; };
struct Value { int kind; union { int i; double d; } as; };
struct Anon { int kind; union { int i; char *s; }; };
int get(Num n, union tagged *t, struct Value v, struct Anon *a) { return n.i + v.as.i; }
"""


def test_unions_skipped_by_default():
    assert "get" in parse_c(UNIONS).unsupported


def test_unions_lenient():
    p = parse_c(UNIONS, lenient=True)
    assert not p.unsupported
    (_, num), (_, tagged), (_, value), (_, anon) = p["get"].params
    assert isinstance(num, CUnion) and num.typedef == "Num" and str(num) == "Num"
    assert num.field("f") == CFloat(32)
    assert isinstance(tagged, CPtr) and tagged.elem.name == "tagged"
    assert tagged.elem.field("l") == CInt(64, True)
    assert isinstance(value, CStruct) and isinstance(value.field("as"), CUnion)
    assert value.field("as").field("d") == CFloat(64)
    assert isinstance(anon.elem.field(None), CUnion)
    assert p.tenv["union tagged"] == tagged.elem


VARIADIC = """
int logf_(int level, const char *fmt, ...) { return level; }
void vlog(const char *fmt, ...);
int plain(int x) { return x; }
int sum(int n, ...) {
    va_list ap; int s = 0;
    va_start(ap, n);
    for (int i = 0; i < n; i++) s += va_arg(ap, int);
    va_end(ap);
    return s;
}
"""


def test_variadic_skipped_by_default():
    p = parse_c(VARIADIC.split("int sum")[0])
    assert p.unsupported["logf_"].startswith("variadic function")
    assert "vlog" not in p.prototypes


def test_variadic_lenient():
    p = parse_c(VARIADIC, lenient=True)
    assert not p.unsupported
    f = p["logf_"]
    assert f.variadic and [n for n, _ in f.params] == ["level", "fmt"]
    assert p.prototypes["vlog"].variadic and len(p.prototypes["vlog"].params) == 1
    assert not p["plain"].variadic
    assert p["sum"].variadic and p["sum"].params == [("n", C_INT)]


SYSTEM = """
#include <stdio.h>
#include <errno.h>
#include <sys/mman.h>
int f(FILE *fp, long off) {
    if (fseek(fp, off, SEEK_END) != 0) return EOF;
    if (errno == ERANGE) return SIGFPE;
    void *m = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (m == MAP_FAILED) return LOG_WARNING;
    double d = DBL_MAX;
    return SEEK_SET;
}
"""


def test_system_names_lenient():
    p = parse_c(SYSTEM, lenient=True)
    assert "f" in p.functions
    for name, v in [("EOF", -1), ("SEEK_SET", 0), ("SEEK_END", 2), ("ERANGE", 34), ("PROT_WRITE", 2),
                    ("MAP_ANONYMOUS", 32), ("LOG_WARNING", 4), ("SIGFPE", 8)]:
        assert p.enums[name] == v


def test_system_names_yield_to_project():
    """A project's own definition of a prelude name wins (macro or enum constant)."""
    src = """
    #define EOF (-2)
    enum level { LOG_DEBUG = 10, LOG_INFO, LOG_WARNING };
    int f(void) { return EOF + LOG_INFO; }
    """
    p = parse_c(src, lenient=True)
    assert p.enums["LOG_INFO"] == 11
    assert "f" in p.functions


def test_bool_enum_typedef():
    src = """
    typedef enum {false, true} bool;
    bool flip(bool b) { return b == true ? false : true; }
    """
    with pytest.raises(CUnsupported, match="parse error"):
        parse_c(src)
    p = parse_c(src, lenient=True)
    assert p.enums["true"] == 1 and p.enums["false"] == 0
    assert "flip" in p.functions


def test_compiler_types_are_opaque():
    src = """
    __uint128_t mul(__uint128_t a, uint64_t b) { return a * b; }
    __m128i x4(__m128i *v) { return *v; }
    struct ctx { jmp_buf jb; int depth; };
    int run(struct ctx *c) { return c->depth; }
    """
    with pytest.raises(CUnsupported):
        parse_c(src)
    p = parse_c(src, lenient=True)
    assert not p.unsupported
    assert p["mul"].ret == COpaque("__uint128_t")
    assert p["x4"].params == [("v", CPtr(COpaque("__m128i")))]
    assert p.structs["ctx"].field("jb") == COpaque("jmp_buf")


def test_constant_errors_do_not_abort():
    src = """
    typedef struct { uint8_t a[60]; } param;
    enum { DUMMY = 1 / (sizeof(param) == 64), AFTER, FIXED = 7 };
    static const int bad = 1 / 0;
    static const int table[2][2] = {{1, 2}, {3, 4}};
    int f(void) { return FIXED; }
    """
    with pytest.raises(CUnsupported, match="division by zero"):
        parse_c(src)
    p = parse_c(src, lenient=True)
    assert "DUMMY" not in p.enums and "AFTER" not in p.enums and p.enums["FIXED"] == 7
    assert "f" in p.functions


RECURSIVE = """
struct node { int key; struct node *left, *right; };
typedef struct node_t { int v; struct node_t *next; } node_t;
typedef struct lst lst;
struct holder { struct later *p; lst *l; FILE *f; struct never *n; };
struct later { int x; struct holder *back; };
struct lst { int v; lst *next; };
int f(struct node *n, node_t *m, struct holder *h) { return n->key; }
"""


def test_recursive_structs_lenient():
    p = parse_c(RECURSIVE, lenient=True)
    (_, n), (_, m), (_, h) = p["f"].params
    node = n.elem
    assert isinstance(node, CStruct) and isinstance(node, CRecStruct) and node.name == "node"
    assert node.field("key") == C_INT
    assert node.field("left") == CPtr(node) and node.field("left").elem is node
    assert node.field("right").elem is node
    assert node == p.structs["node"] and hash(node) == hash(p.structs["node"])
    assert "node" in repr(node) and str(node) == "struct node"
    nt = m.elem
    assert nt.name == "node_t" and nt.field("next").elem is nt
    assert p.tenv["node_t"] is nt
    # pointers to tags defined later resolve to the same struct; never-defined tags stay opaque
    hold = h.elem
    assert hold.field("p").elem is p.structs["later"]
    assert p.structs["later"].field("back").elem is hold
    assert hold.field("l").elem is p.structs["lst"] and p.structs["lst"].field("next").elem is p.structs["lst"]
    assert hold.field("f") == CPtr(CVoid()) and hold.field("n") == CPtr(CVoid())


def test_recursive_structs_default_unchanged():
    p = parse_c(RECURSIVE)
    node = p["f"].params[0][1].elem
    assert type(node) is CStruct and node.field("left") == CPtr(CVoid())
    assert p.structs["holder"].field("p") == CPtr(CVoid())


def test_default_mode_unchanged_on_plain_code():
    src = """
    struct pt { int x, y; };
    static const int K = 3;
    int add(struct pt *p, int n) { return p->x + n + K + true; }
    """
    a, b = parse_c(src), parse_c(src, lenient=True)
    assert [(n, str(t)) for n, t in a["add"].params] == [(n, str(t)) for n, t in b["add"].params]
    assert a.structs["pt"].fields == b.structs["pt"].fields and a["add"].ret == b["add"].ret
    assert a.consts == b.consts and not a.unsupported and not b.unsupported
    assert not a["add"].variadic and "#lenient" not in a.tenv

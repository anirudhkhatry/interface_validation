"""W1-decls: declarations of arbitrary C (semadapt/cbmc/decls.py) and printing them back as C."""
import shutil
import subprocess
from pathlib import Path

import pytest

from semadapt.cbmc.decls import Decls, c_type, extract, extract_source, is_fully_typed, project_sources, sizeof
from semadapt.types import (C_CHAR, C_INT, C_LONG, C_SIZE, C_UCHAR, CArray, CEnum, CFloat, CFunPtr, CInt,
                            COpaque, CPtr, CStruct, CUnion, CVoid, c_decl)

CBENCH = Path("/nas/CRUST-bench-COLM/CRUST-bench/datasets/CBench")
needs_gcc = pytest.mark.skipif(shutil.which("gcc") is None, reason="needs gcc")


def fn(d: Decls, name):
    return d.functions[name]


def compiles(c_src: str, tmp_path) -> str:
    """gcc -fsyntax-only with the real system headers; returns stderr ('' = ok)."""
    p = tmp_path / "check.c"
    p.write_text(c_src)
    r = subprocess.run(["gcc", "-fsyntax-only", "-std=gnu11", "-Werror=incompatible-pointer-types", str(p)],
                       capture_output=True, text=True)
    return r.stderr if r.returncode else ""


# ------------------------------------------------------------------------------ printing


def test_c_decl_declarators():
    assert c_decl(CArray(C_INT, 4), "a") == "int a[4]"
    assert c_decl(CPtr(CArray(C_INT, 4)), "p") == "int (*p)[4]"
    assert c_decl(CFunPtr(C_INT, (C_INT,)), "f") == "int (*f)(int)"
    assert c_decl(CArray(CFunPtr(C_INT, (C_INT,)), 3), "fs") == "int (*fs[3])(int)"
    assert c_decl(CPtr(CFunPtr(CVoid(), ())), "pf") == "void (**pf)(void)"
    assert c_decl(CPtr(CPtr(C_CHAR, True)), "pp") == "const char **pp"
    assert c_decl(CPtr(CPtr(C_CHAR), True), "q") == "char *const *q"
    assert c_decl(CArray(CArray(C_UCHAR, 3), 2), "m") == "unsigned char m[2][3]"
    assert c_decl(CFunPtr(CFunPtr(C_INT, ()), (C_LONG,)), "g") == "int (*(*g)(long))(void)"
    assert c_decl(CFunPtr(CPtr(CFunPtr(C_INT, ())), (C_LONG,)), "g") == "int (**(*g)(long))(void)"
    assert str(CArray(C_INT, None)) == "int []"
    assert str(CFloat(32)) == "float" and str(CFloat(64)) == "double" and str(CFloat(80)) == "long double"
    assert str(CUnion("u", ((None, C_INT),))) == "union u"
    assert str(CEnum("color", (("RED", 0),))) == "enum color"
    assert str(CEnum("__anon_x_1", (("A", -1),))) == "int"         # unnameable: its integer type
    assert str(CEnum("e", (("A", 1),), "E")) == "E"
    assert str(COpaque("va_list")) == "va_list"
    assert CEnum("e", (("A", 1), ("B", 2))).int_type == CInt(32, False)
    assert CEnum("e", (("A", -1),)).int_type == CInt(32, True)


def test_existing_types_unchanged():
    assert str(C_INT) == "int" and str(CPtr(C_CHAR, True)) == "const char*"
    assert str(CStruct("s", ())) == "struct s" and str(CStruct("a", (), "A")) == "A"
    assert str(CFunPtr(C_INT, (C_INT,))) == "int(*)(int)"


# ----------------------------------------------------------------------------- snippets

SNIPPET = r"""
#include <stdio.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

typedef struct node { int v; struct node *next; } node_t;          /* self-referential */
typedef struct { float x; double y; long double z; } pt;           /* floats */
union num { int i; float f; unsigned char b[4]; };                 /* union */
enum color { RED, GREEN = 5, BLUE, MASK = 1 << 4 };                 /* enum */
typedef enum { NEG = -1, ZERO } sgn;
typedef int (*cmp_fn)(const void *, const void *);
struct fam { size_t n; int data[]; };                              /* flexible array member */
struct cb { void (*on)(int, void *); cmp_fn cmp; char name[16 * 2]; double m[2][3]; };
typedef unsigned char u8; typedef u8 byte; typedef byte octet;      /* typedef chain */
struct opaque;                                                      /* never defined */
struct tagged { int kind; union { long l; char *s; }; struct { int a, b; } pair; unsigned flag : 1; };
typedef struct tree tree_t;
struct tree { tree_t *kids[2]; struct leaf { tree_t *owner; int w; } *leaves; };

int logf_(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static inline __attribute__((always_inline)) int add(int a, int b) { return ({ int t = a + b; t; }); }
int sum(node_t *n) { int s = 0; while (n) { s += n->v; n = n->next; } return s; }
octet first(const octet **pp, struct opaque *o, FILE *f, va_list ap);
int (*getf(void))(int);
void arr(int a[10], char *argv[], const double m[][3]);
double dot(const pt *a, const pt *b);
union num bits(float f) __attribute__((const));
enum color next_color(enum color c);
sgn sign(int x);
void sort(void *base, size_t n, size_t sz, cmp_fn cmp);
void walk(struct tree *t, void (*visit)(struct tree *, void *), void *ctx);
struct fam *fam_new(size_t n);
void fill(int64_t **out, uint32_t n);
int kr(a, b) int a; char *b; { return a; }
long legacy();
int table[] = {1, 2, 3};
static const char greeting[] = "hello";
extern int ext_arr[];
struct cb callbacks[4];
"""


@pytest.fixture(scope="module")
def snip():
    return extract_source(SNIPPET)


def test_all_functions_found(snip):
    assert set(snip.functions) == {"logf_", "add", "sum", "first", "getf", "arr", "dot", "bits", "next_color",
                                   "sign", "sort", "walk", "fam_new", "fill", "kr", "legacy"}
    assert snip.files["src.c"].status == "ok"
    assert fn(snip, "sum").defined and not fn(snip, "dot").defined
    assert fn(snip, "add").static and fn(snip, "add").inline
    assert fn(snip, "sum").file == "src.c" and fn(snip, "sum").line == 24


def test_floats_and_unions(snip):
    assert snip.structs["pt"].fields == (("x", CFloat(32)), ("y", CFloat(64)), ("z", CFloat(80)))
    u = snip.unions["num"]
    assert u.fields == (("i", C_INT), ("f", CFloat(32)), ("b", CArray(C_UCHAR, 4)))
    assert fn(snip, "bits").ret == u and fn(snip, "bits").params == [("f", CFloat(32))]
    assert fn(snip, "dot").ret == CFloat(64)
    assert sizeof(u) == 4 and sizeof(snip.structs["pt"]) == 32


def test_enums(snip):
    c = snip.enums["color"]
    assert c.values == (("RED", 0), ("GREEN", 5), ("BLUE", 6), ("MASK", 16))
    assert fn(snip, "next_color").ret == c
    s = snip.enums["sgn"]
    assert s.values == (("NEG", -1), ("ZERO", 0)) and str(s) == "sgn" and s.int_type == C_INT
    assert snip.enum_consts["BLUE"] == 6


def test_arrays_in_structs_and_function_pointer_fields(snip):
    cb = snip.structs["cb"]
    assert cb.field("on") == CFunPtr(CVoid(), (C_INT, CPtr(CVoid())))
    assert cb.field("cmp") == CFunPtr(C_INT, (CPtr(CVoid(), True), CPtr(CVoid(), True)))
    assert cb.field("name") == CArray(C_CHAR, 32)
    assert cb.field("m") == CArray(CArray(CFloat(64), 3), 2)
    assert snip.globals["callbacks"].type == CArray(cb, 4)


def test_pointers_to_pointers_and_array_params(snip):
    f = fn(snip, "first")
    assert f.params[0] == ("pp", CPtr(CPtr(C_UCHAR, True)))
    a = fn(snip, "arr")
    assert a.params == [("a", CPtr(C_INT)), ("argv", CPtr(CPtr(C_CHAR))),
                        ("m", CPtr(CArray(CFloat(64), 3), True))]
    assert fn(snip, "fill").params[0] == ("out", CPtr(CPtr(C_LONG)))
    assert a.param_spellings == ["int [10]", "char *[]", "const double [][3]"]


def test_variadic_and_unprototyped(snip):
    f = fn(snip, "logf_")
    assert f.variadic and f.params == [("fmt", CPtr(C_CHAR, True))]
    assert str(f) == "int logf_(const char *fmt, ...)"
    assert not fn(snip, "legacy").prototyped and str(fn(snip, "legacy")) == "long legacy()"
    assert fn(snip, "kr").params == [("a", C_INT), ("b", CPtr(C_CHAR))]
    assert str(fn(snip, "getf")) == "int (*getf(void))(int)"


def test_flexible_array_member(snip):
    assert snip.structs["fam"].fields == (("n", C_SIZE), ("data", CArray(C_INT, None)))
    assert fn(snip, "fam_new").ret == CPtr(snip.structs["fam"])
    assert sizeof(snip.structs["fam"]) == 8


def test_self_referential_structs(snip):
    node = snip.structs["node"]
    assert node.field("next") == CPtr(CStruct("node", ()))           # shallow reference
    assert snip.resolve(node.field("next").elem) == node
    assert fn(snip, "sum").params == [("n", CPtr(CStruct("node", ())))]
    tree = snip.structs["tree"]                                       # mutual recursion via a typedef
    assert tree.field("kids") == CArray(CPtr(CStruct("tree", ())), 2)
    leaf = snip.resolve(tree.field("leaves").elem)
    assert leaf.field("owner") == CPtr(CStruct("tree", ()))
    assert is_fully_typed(fn(snip, "walk").params[0][1], snip)


def test_typedef_chain_and_anonymous_members(snip):
    assert snip.typedefs["octet"] == C_UCHAR
    assert fn(snip, "first").ret == C_UCHAR and fn(snip, "first").ret_spelling == "octet"
    t = snip.structs["tagged"]
    names = [n for n, _ in t.fields]
    assert names == ["kind", None, "pair", "flag"]
    assert isinstance(t.fields[1][1], CUnion) and t.fields[1][1].fields == (("l", C_LONG), ("s", CPtr(C_CHAR)))
    assert snip.bitfields[("tagged", "flag")] == 1
    assert c_type(t.fields[2][1]) == "struct { int a; int b; }"


def test_opaque_and_incomplete(snip):
    f = fn(snip, "first")
    assert f.params[1] == ("o", CPtr(CStruct("opaque", ())))
    assert f.params[2] == ("f", CPtr(CStruct("_IO_FILE", (), "FILE"))) and c_type(f.params[2][1]) == "FILE *"
    assert f.params[3] == ("ap", COpaque("va_list"))
    assert "struct opaque" in snip.incomplete
    assert not snip.fully_typed("first") and snip.fully_typed("sort")


def test_globals(snip):
    g = snip.globals
    assert g["table"].type == CArray(C_INT, 3)
    assert g["greeting"].type == CArray(C_CHAR, 6) and g["greeting"].static
    assert g["ext_arr"].type == CArray(C_INT, None) and g["ext_arr"].extern


@needs_gcc
def test_printed_declarations_compile(snip, tmp_path):
    """Every extracted type and prototype, printed back, is accepted by gcc against the original."""
    out = [SNIPPET]
    for f in snip.functions.values():
        out.append(f.c_prototype() + ";")
    for i, t in enumerate([*snip.structs.values(), *snip.unions.values(), *snip.enums.values(),
                           *snip.typedefs.values(), *(g.type for g in snip.globals.values())]):
        if isinstance(t, CArray) and t.n is None:
            continue
        out.append(c_decl(t, f"v{i}") + ";")
    for st in snip.structs.values():
        for n, ft in st.fields:
            if n and (st.name, n) not in snip.bitfields and "__anon" not in repr(ft):
                out.append(f"_Static_assert(__builtin_types_compatible_p(__typeof__((({c_type(st)} *)0)->{n}), "
                           f"{c_type(ft)}), \"{st.name}.{n}\");")
        if all(n is None or (st.name, n) not in snip.bitfields for n, _ in st.fields) and st.name != "fam":
            out.append(f"_Static_assert(sizeof({c_type(st)}) == {sizeof(st)}, \"size {st.name}\");")
    assert compiles("\n".join(out), tmp_path) == ""


def test_gnu_extensions_and_unknown_macros():
    d = extract_source(r"""
        #define API_EXPORT
        typedef int __attribute__((aligned(8))) aligned_int;
        struct __attribute__((packed)) pk { char c; int i; };
        __extension__ typedef unsigned long long u64;
        extern int quiet(int x) __attribute__((nonnull)) __asm__("quiet_impl");
        int restricted(char *__restrict dst, const char *__restrict src);
        static __inline__ int inl(void) { __asm__ volatile("nop"); return 0; }
        DLL_PUBLIC int decorated(void);
        mystery_t make_mystery(int k);
        int after(void);
        typeof(int) weird;
        void nested(void) { int helper(int x) { return x; } helper(1); }
        unsigned __int128 wide(unsigned __int128 a);
    """)
    for name in ("quiet", "restricted", "inl", "decorated", "make_mystery", "after", "nested", "wide"):
        assert name in d.functions, name
    rep = d.files["src.c"]
    assert "DLL_PUBLIC" in rep.erased_names and "mystery_t" in rep.opaque_names
    assert d.functions["make_mystery"].ret == COpaque("mystery_t")
    assert d.functions["wide"].ret == COpaque("unsigned __int128")
    assert d.typedefs["u64"] == C_SIZE and d.typedefs["aligned_int"] == C_INT
    assert d.functions["restricted"].params[0] == ("dst", CPtr(C_CHAR))
    assert "helper" not in d.functions                                   # bodies are never parsed
    assert rep.status == "partial" and any("typeof" in s for _, _, s in rep.dropped)


def test_unparseable_file_does_not_lose_others(tmp_path):
    (tmp_path / "good.c").write_text("int good(int x) { return x; }\n")
    (tmp_path / "bad.c").write_text('#include "missing_dir/../../../../../../../../../x.h"\n#error boom\n')
    (tmp_path / "half.c").write_text("int ok1(void);\nint broken(int x) = ;\nint ok2(char *s);\n")
    d = extract(tmp_path)
    assert "good" in d.functions and "ok1" in d.functions and "ok2" in d.functions
    assert d.files["bad.c"].status == "failed" and d.files["bad.c"].error
    assert d.files["half.c"].status == "partial" and "broken" not in d.functions


def test_migration_json_sources(tmp_path):
    (tmp_path / "a.c").write_text("int a(void) { return 1; }\n")
    (tmp_path / "b.c").write_text("int b(void) { return 2; }\n")
    (tmp_path / "migration.json").write_text('{"name": "x", "sources": ["a.c"]}')
    assert set(extract(tmp_path).functions) == {"a"}


def test_sig_bridge(snip):
    s = fn(snip, "sort").sig
    assert s.name == "sort" and s.params[1] == ("n", C_SIZE)


# --------------------------------------------------------------------------- CRUST-bench

needs_cbench = pytest.mark.skipif(not CBENCH.is_dir(), reason="CRUST-bench not available")


def _project(name):
    p = CBENCH / name
    return extract(p, project_sources(p))


@needs_cbench
def test_cbench_bigint_header_only():
    d = _project("bigint")
    big = d.structs["bigint"]
    assert big == CStruct("bigint", (("is_negative", CInt(8, False, True)), ("digits", CPtr(C_LONG)),
                                     ("size", C_SIZE)), "bigint")
    assert len(d.functions) == 35 and all(d.fully_typed(f) for f in d.functions.values())
    add = d.functions["bigint_add"]
    assert add.params == [("a", big), ("b", big)] and add.ret == big and add.file == "src/bigint.h"
    assert str(d.functions["bigint_zero"]) == "bigint bigint_zero()"


@needs_cbench
def test_cbench_tisp_unity_build_and_pointer_typedef_cycles():
    d = _project("tisp")
    val = d.structs["Val"]
    assert d.typedefs["Val"] == CPtr(CStruct("Val", ()))
    assert all(d.fully_typed(f) for f in d.functions.values())
    assert d.functions["tsp_lstlen"].params == [("v", CPtr(CStruct("Val", ())))]
    assert isinstance(val.field("v"), CUnion)
    # tib/string.c is a fragment #included by tisp.c: parsed alone it is partial, its functions
    # come from tisp.c's translation unit, fully typed
    assert d.files["tib/string.c"].status == "partial"
    assert d.functions["val_string"].params[0][1] == CPtr(CStruct("Tsp", ()))


@needs_cbench
def test_cbench_gfc_remapped_header_and_libutf_anonymous_union():
    d = _project("gfc")
    assert d.files["src/gfc.c"].missing_headers[0].startswith("gfc/gfc.h -> ")
    assert all(d.fully_typed(f) for f in d.functions.values()) and len(d.functions) == 9
    u = _project("libutf")
    s = u.structs["utf8_string_s"]
    assert any(n is None and isinstance(t, CUnion) for n, t in s.fields)
    assert all(u.fully_typed(f) for f in u.functions.values())

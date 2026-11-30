"""Three corrections to the type layer (2026-11-25), found by the types-only repair run
(eval/mtypes_types_only): C casts in the relation of a scalar slot, C's int -> float operand conversion
as a `Conv` obligation, and writes through a parameter the function frees on every path."""
import z3

from semadapt.mtypes import check_proposal, load, lower_source
from semadapt.mtypes.config import CheckerConfig
from semadapt.mtypes.core import relation_formula


def check(tmp_path, src, doc, config=None):
    (tmp_path / "a.c").write_text(src)
    s = load(str(tmp_path))
    return check_proposal(lower_source(s, config=config), doc, source=s, config=config)


def holds(rel, env, *facts):
    s = z3.Solver()
    s.add(relation_formula(rel, env), *facts)
    return s.check() == z3.sat


def test_casts_in_a_scalar_relation():
    x, y, c, d = z3.Ints("x y c d")
    env = {"item": x, "item'": y, "ch": c, "ch'": d}
    assert holds("item' == (uintptr_t) item", env, x == 5, y == 5)
    assert not holds("item' == (uintptr_t)item", env, x == 5, y == 6)
    assert holds("ch' == (unsigned char) ch", env, c == -1, d == 255)        # wraps to the type
    assert not holds("ch' == (unsigned char)ch", env, c == -1, d == -1)
    assert holds("item' == ch * (int) item + 1", env, c == 3, x == 4, y == 13)  # binds like a C cast
    assert holds("item' == (item) - 1", env, x == 3, y == 2)                 # a parenthesised name: no cast


def test_casts_follow_array_pointers(tmp_path):
    src = "unsigned long tok(void *p) { return (unsigned long) p; }\n"
    doc = {"functions": {"tok": {"params": {"p": {"type": "usize", "relation": "p' == (uintptr_t) p"}},
                                 "ret": "usize"}}}
    assert check(tmp_path, src, doc)[2].status != "invalid"
    off = CheckerConfig().replace(array_pointers=False)
    assert check(tmp_path, src, doc, off)[2].status == "invalid"             # before 6177375: no casts


def test_int_to_float_operand_is_a_conversion(tmp_path):
    src = "double scale(double v, unsigned long n) { v /= n; return v * n; }\n"
    doc = {"functions": {"scale": {"params": {"v": "f64", "n": "usize"}, "ret": "f64"}}}
    text, _, res, _, _ = check(tmp_path, src, doc)
    assert res.status == "accepted", text
    assert "as f64" in text                                                 # the Rust code owes the cast
    draft_conv = CheckerConfig().replace(conv=False)
    assert check(tmp_path, src, doc, draft_conv)[2].status == "rejected"    # no Rust `/` on (f64, usize)


DESTROY = """
#include <stdlib.h>
struct node { int v; };
struct t { struct node *root; };
void destroy(struct t *tree) { struct node *n = tree->root; n->v = 0; free(tree); }
void maybe(struct t *tree, int k) { struct node *n = tree->root; n->v = 0; if (k) free(tree); }
"""


def test_writes_before_an_unconditional_free_are_not_lost(tmp_path):
    def doc(**params):
        return {"structs": {"node": {"rust": "Node", "fields": {"v": "i32"}},
                            "t": {"rust": "T", "fields": {"root": "Box<Node>"}}},
                "functions": {f: {"params": p, "ret": "()", "locals": {"n": "&mut Node"}} for f, p in params.items()}}
    text, _, res, _, _ = check(tmp_path, DESTROY, doc(destroy={"tree": "Box<T>"}, maybe={"tree": "&mut T", "k": "i32"}))
    assert "In destroy" not in text, text                                   # Box<T> by value, written, freed
    text, _, res, _, _ = check(tmp_path, DESTROY, doc(destroy={"tree": "Box<T>"}, maybe={"tree": "Box<T>", "k": "i32"}))
    assert res.status == "rejected" and "In maybe" in text                  # freed on one path only: still lost


def test_implication_and_equivalence_in_the_type_layer():
    # the relation grammar has `=>` (right-associative) and `<=>` (left-associative), looser than `||`
    # and tighter than `? :`, as refine_logic reads them; the type layer used to reject both
    a, b, c = z3.Ints("a b c")
    env = {"a": a, "b": b, "c": c}
    assert holds("a == 1 => b == 2", env, a == 0, b == 5)                   # false premise
    assert not holds("a == 1 => b == 2", env, a == 1, b == 5)
    assert not holds("a == 1 => b == 2 => c == 3", env, a == 1, b == 2, c == 0)
    assert holds("a == 1 || b == 2 => c == 3", env, a == 0, b == 0, c == 9)  # (a || b) => c
    assert holds("a == 1 <=> b == 2", env, a == 0, b == 0)
    assert not holds("a == 1 <=> b == 2", env, a == 1, b == 0)
    assert holds("a >= 1 => b <= 2", env, a == 0, b == 9)                    # `>=` / `<=` untouched
    assert not holds("a == 1 ? b == 2 => c == 3 : c == 4", env, a == 1, b == 2, c == 0)


def test_relation_errors_quote_the_relation_as_written():
    import pytest
    from semadapt.mtypes.core import MTypeError
    with pytest.raises(MTypeError, match=r"`t == 0 => x'\.0 == x`"):
        relation_formula("t == 0 => x'.0 == x", {"t": z3.Int("t"), "x": z3.Int("x")})


def test_types_with_null_live(tmp_path):
    # rule Null-Live (Rust's deferred `let p;`): the type layer plus dead constant stores, nothing else
    cfg = CheckerConfig.types_with_null_live()
    assert set(cfg.off()) == {"relations", "null_narrow_vars", "null_narrow_fields", "value_ranges", "path_facts"}
    src = ("#include <stdlib.h>\nint get(int *buf) {\n  int *p = NULL;\n  p = buf;\n  return *p;\n}\n")
    doc = {"functions": {"get": {"params": {"buf": "&i32"}, "ret": "i32", "locals": {"p": "&i32"}}}}
    text, _, res, _, _ = check(tmp_path, src, doc, cfg)
    assert res.status == "accepted" and "rule Null-Live" in text, text
    assert check(tmp_path, src, doc, CheckerConfig.no_static_analysis())[2].status == "rejected"


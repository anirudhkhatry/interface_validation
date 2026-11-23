"""The refinement layer (semadapt/mtypes/refine.py): the logic, VC1–VC5 on small C programs, and the
relation-bearing proposals of eval/mtypes_refine/."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from semadapt.cfront import parse_c
from semadapt.mtypes import lower_source
from semadapt.mtypes import refine_logic as RL
from semadapt.mtypes.refine import LIMITATIONS, check_project, check_relations, type_layer_doc

ROOT = Path(__file__).resolve().parent.parent


def run(src: str, doc: dict):
    prog = parse_c(src)
    funcs = lower_source(src)
    return check_relations(funcs, doc, None, dict(prog.enums))


def vcs(res) -> list:
    return [c.vc for c in res.conflicts]


# ------------------------------------------------------------------ the logic


def test_parse_precedence_and_show():
    e = RL.parse("(none(x') <=> x == t->nil) && (is_some(x') => some(x') == x)")
    assert isinstance(e, RL.Bin) and e.op == "&&"
    assert RL.show(RL.parse("len(v') == *length")) == "(len(v') == *length)"
    assert RL.parse("variant(c') == Color::Red").b == RL.Path("Color", "Red")


def test_parse_errors_are_reported():
    with pytest.raises(RL.RefineError):
        RL.parse("none(x') <=>")
    with pytest.raises(RL.RefineError):
        RL.parse("x == (y")


def test_rust_sorts():
    s = RL.RustSorts({"Color": (("Red", 0), ("Black", 1))}, {"Node"})
    assert s.of("Option<Rc<RefCell<Node>>>").kind == "opt"
    assert s.of("Option<Rc<RefCell<Node>>>").inner.kind == "ptr"
    assert s.of("&mut Vec<u8>").kind == "seq"
    assert s.of("Result<(), ()>").kind == "res"
    assert s.of("&mut usize").kind == "ptr" and s.of("&mut usize").inner.kind == "int"
    assert s.of("Color").kind == "enum"
    with pytest.raises(RL.RefineError):
        s.of("(i32, i32)")


# ------------------------------------------------------------------ small programs

LIST = """
struct node { int key; struct node *next; };
struct list { struct node *head; struct node *nil; };
int count(struct list *l) {
    int n = 0;
    struct node *p = l->head;
    while (p != l->nil) { n = n + 1; p = p->next; }
    return n;
}
int has_null(struct list *l) {
    struct node *p = l->head;
    if (p == NULL) return 1;
    return 0;
}
"""


def list_doc(next_rel=None, p_rel=None):
    nil = "(none(next') <=> next == l.nil) && (is_some(next') => some(next') == next)"
    nil_p = "(none(p') <=> p == l->nil) && (is_some(p') => some(p') == p)"
    o = "Option<Box<Node>>"
    return {
        "structs": {
            "node": {"rust": "Node", "fields": {"key": "i32", "next": o}, "context": {"l": "list"},
                     "relations": {"next": next_rel or nil}},
            "list": {"rust": "List", "fields": {"head": o, "nil": "Box<Node>"},
                     "relations": {"head": "(none(head') <=> head == nil) && (is_some(head') => some(head') == head)"}}},
        "functions": {
            "count": {"params": {"l": "&List"}, "ret": "i32",
                      "locals": {"n": "i32", "p": {"type": o, "relation": p_rel or nil_p}}},
        },
    }


def test_sentinel_list_accepted():
    res = run(LIST, list_doc())
    assert res.ok, res.text()
    assert res.stats["VC4"]["checked"] >= 1 and res.stats["VC2"]["checked"] >= 2


def test_vc2_null_vs_sentinel_flow():
    # the field uses NULL for None, the cursor the sentinel: p = p->next passes Some(nil) for None
    res = run(LIST, list_doc(next_rel="(none(next') <=> next == NULL) && (is_some(next') => some(next') == next)"))
    assert "VC2" in vcs(res), res.text()
    c = next(c for c in res.conflicts if c.vc == "VC2")
    assert c.function == "count" and "p->next" in c.text
    assert any(r[1].startswith("field next") for r in c.relations)


def test_vc4_condition_not_decidable():
    # the cursor's None is NULL: `p != l->nil` cannot be decided from p'
    res = run(LIST, list_doc(p_rel="(none(p') <=> p == NULL) && (is_some(p') => some(p') == p)"))
    assert "VC4" in vcs(res) or "VC2" in vcs(res), res.text()


def test_vc1_undetermined_some():
    res = run(LIST, list_doc(next_rel="none(next') <=> next == l.nil"))
    c = [c for c in res.conflicts if c.vc == "VC1"]
    assert c and "does not determine" in c[0].message


def test_vc1_unsatisfiable():
    src = "enum { RED, BLACK }; struct n { int color; }; void f(struct n *x) { x->color = RED; }"
    doc = {"enums": {"Color": {"Red": 0, "Black": 1}},
           "structs": {"n": {"rust": "N", "fields": {"color": "Color"}, "relations": {
               "color": "(variant(color') == Color::Red <=> color == 1) && "
                        "(variant(color') == Color::Black <=> color == BLACK)"}}},
           "functions": {"f": {"params": {"x": "&mut N"}}}}
    res = run(src, doc)
    assert "VC1" in vcs(res) and "unsatisfiable" in res.conflicts[0].message


def test_vc5_enum_constant():
    src = "enum { RED, BLACK, GREEN }; struct n { int color; }; void f(struct n *x) { x->color = GREEN; }"
    doc = {"enums": {"Color": {"Red": 0, "Black": 1}},
           "structs": {"n": {"rust": "N", "fields": {"color": "Color"}, "relations": {
               "color": "(variant(color') == Color::Red <=> color == RED) && "
                        "(variant(color') == Color::Black <=> color == BLACK)"}}},
           "functions": {"f": {"params": {"x": "&mut N"}}}}
    res = run(src, doc)
    assert vcs(res) == ["VC5"], res.text()
    assert "constant 2" in res.conflicts[0].message
    doc_ok = json.loads(json.dumps(doc).replace("GREEN", "BLACK"))
    assert run(src.replace("x->color = GREEN", "x->color = BLACK"), doc_ok).ok


RESULT = """
int step(int *n) { if (*n > 10) return -1; *n = *n + 1; return 0; }
int twice(int *n) { int err = step(n); if (err) return err; return step(n); }
"""
RES = {"type": "Result<(), ()>", "relation": "(is_ok(ret') <=> ret == 0) && (is_err(ret') <=> ret == -1)"}


def result_doc(step_ret=RES):
    err = {"type": "Result<(), ()>", "relation": "(is_ok(err') <=> err == 0) && (is_err(err') <=> err == -1)"}
    return {"functions": {"step": {"params": {"n": "&mut i32"}, "ret": step_ret},
                          "twice": {"params": {"n": "&mut i32"}, "ret": RES, "locals": {"err": err}}}}


def test_result_accepted():
    res = run(RESULT, result_doc())
    assert res.ok, res.text()


def test_result_swapped_in_callee():
    res = run(RESULT, result_doc({"type": "Result<(), ()>",
                                  "relation": "(is_ok(ret') <=> ret == -1) && (is_err(ret') <=> ret == 0)"}))
    assert not res.ok
    assert any(c.function == "twice" and c.vc == "VC2" for c in res.conflicts), res.text()


def test_result_constant_without_value():
    res = run(RESULT.replace("return -1", "return -2"), result_doc())
    assert any(c.vc == "VC5" and "-2" in c.message for c in res.conflicts), res.text()


SENT = """
#include <stddef.h>
struct q { size_t head; size_t size; };
void reset(struct q *b) { b->head = -1; }
size_t first(struct q *b) { if (b->head == -1) return 0; return b->head + 1; }
"""


def sent_doc(rel):
    return {"structs": {"q": {"rust": "Q", "fields": {"head": "Option<usize>", "size": "usize"},
                              "relations": {"head": rel}}},
            "functions": {"reset": {"params": {"b": "&mut Q"}},
                          "first": {"params": {"b": "&Q"}, "ret": "usize"}}}


def test_size_max_sentinel():
    ok = "(none(head') <=> head == SIZE_MAX) && (is_some(head') => some(head') == head)"
    assert run(SENT, sent_doc(ok)).ok
    bad = "(none(head') <=> size == 0) && (is_some(head') => some(head') == head)"
    res = run(SENT, sent_doc(bad))
    assert "VC4" in vcs(res), res.text()


def test_group_parameters():
    src = """
int grow(char **data, int *length, int *capacity) {
    if (*length + 1 > *capacity) { *capacity = *capacity * 2 + 1; }
    return 0;
}"""
    g = {"type": "&mut Vec<u8>", "name": "v", "relation": "len(v') == *length && cap(v') == *capacity"}
    doc = {"functions": {"grow": {"params": {"(data, length, capacity)": g}, "ret": "i32"}}}
    res = run(src, doc)
    # without an invariant, *length may be negative: no Vec (totality)
    assert vcs(res) == ["VC1"] and "not total" in res.conflicts[0].message
    g = dict(g, invariant="0 <= *length && *length <= *capacity")
    doc = {"functions": {"grow": {"params": {"(data, length, capacity)": g}, "ret": "i32"}}}
    res = run(src, doc)
    assert res.ok, res.text()
    assert res.stats.get("VC4", {}).get("checked", 0) == 1
    g2 = dict(g, relation="len(v') == *length && cap(v') == *capacity && (*data == NULL <=> *length == 0)")
    src2 = src.replace("*capacity = *capacity * 2 + 1;", "*capacity = *capacity * 2 + 1; *data = 0;")
    res = run(src2, {"functions": {"grow": {"params": {"(data, length, capacity)": g2}, "ret": "i32"}}})
    assert not res.ok


def test_result_fields_and_limitations():
    res = run(RESULT, result_doc())
    assert res.limitations == LIMITATIONS
    assert any("Array bounds" in l for l in res.limitations)
    assert any("early return" in l for l in res.limitations)
    js = res.to_json()
    assert set(js) >= {"ok", "conflicts", "notes", "unsupported", "limitations", "relations"}


def test_unsupported_is_reported_not_dropped():
    doc = result_doc()
    doc["functions"]["step"]["ret"] = {"type": "Result<(), ()>", "relation": "is_ok(ret') <=> "}
    res = run(RESULT, doc)
    assert any("cannot parse" in u for u in res.unsupported)


def test_conflict_has_counterexample_state():
    res = run(LIST, list_doc(next_rel="(none(next') <=> next == NULL) && (is_some(next') => some(next') == next)"))
    c = next(c for c in res.conflicts if c.vc == "VC2")
    assert "C" in c.counterexample and "p->next" in c.counterexample["C"]


# ------------------------------------------------------------------ the evaluation proposals

EVAL = ROOT / "eval" / "mtypes_refine"


def _eval(project, name):
    doc = json.loads((EVAL / project / name).read_text())
    doc.pop("expect", None), doc.pop("why", None)
    src = ROOT / doc.pop("source", f"datasets/{project}")
    return check_project(src, doc)


@pytest.mark.skipif(not (EVAL / "rbtree-lab").is_dir(), reason="no evaluation proposals")
def test_rbtree_mutants_caught_beyond_correct():
    base = {(c.vc, c.function, c.line) for c in _eval("rbtree-lab", "correct.json").conflicts}
    for m in ("mut_links_null.json", "mut_find_cursor_null.json", "mut_red_is_1.json", "mut_left_undetermined.json"):
        new = [c for c in _eval("rbtree-lab", m).conflicts if (c.vc, c.function, c.line) not in base]
        assert new, m


def test_type_layer_doc_strips_new_relations():
    doc = result_doc()
    doc["functions"]["step"]["params"]["(a, b)"] = {"type": "&mut Vec<u8>", "relation": "len(v') == *b"}
    out, notes = type_layer_doc(doc)
    assert out["functions"]["step"]["ret"] == "Result<(), ()>"
    assert "(a, b)" not in out["functions"]["step"]["params"]
    assert any("group" in n for n in notes) and len(notes) == 4   # step.ret, twice.ret, twice.err, the group


def test_totality_catches_len_cap_swap():
    src = "int f(char **data, int *length, int *capacity) { return 0; }"
    g = {"type": "&mut Vec<u8>", "name": "v", "invariant": "0 <= *length && *length <= *capacity",
         "relation": "len(v') == *capacity && cap(v') == *length"}
    res = run(src, {"functions": {"f": {"params": {"(data, length, capacity)": g}, "ret": "i32"}}})
    c = [c for c in res.conflicts if c.vc == "VC1"]
    assert c and "not total" in c[0].message, res.text()


def test_sugar():
    a = RL.parse("ret' == (ret == SIZE_MAX ? None : Some(ret))")
    b = RL.parse("((ret == SIZE_MAX) => none(ret')) && (!(ret == SIZE_MAX) => (is_some(ret') && some(ret') == ret))")
    assert RL.show(a) == RL.show(b)
    assert RL.show(RL.parse("r' == Ok(())")) == "is_ok(r')"
    with pytest.raises(RL.RefineError):
        RL.parse("x == None")
    assert run(SENT, sent_doc("head' == (head == SIZE_MAX ? None : Some(head))")).ok


PRE = """
int take(int *n, int k) { *n = *n - k; return 0; }
int use(int *n) { if (*n >= 2) return take(n, 2); return take(n, 5); }
"""


def test_precondition_at_call():
    doc = {"functions": {"take": {"params": {"n": "&mut i32", "k": "i32"}, "ret": "i32",
                                  "requires": ["k <= *n"]},
                         "use": {"params": {"n": "&mut i32"}, "ret": "i32"}}}
    res = run(PRE, doc)
    c = [c for c in res.conflicts if c.vc == "VC7"]
    assert len(c) == 1 and "5" in c[0].text, res.text()


ELEM = """
#include <stddef.h>
struct it { size_t *data; size_t size; };
void push(struct it *i, size_t v) { i->data[i->size] = v; }
size_t get(struct it *i, size_t k) { return i->data[k]; }
"""


def elem_doc(requires=True):
    d = {"structs": {"it": {"rust": "It", "fields": {"data": {"type": "Vec<usize>", "elements": "x != SIZE_MAX"},
                                                     "size": "usize"}}},
         "functions": {"push": {"params": {"i": "&mut It", "v": "usize"}},
                       "get": {"params": {"i": "&It", "k": "usize"},
                               "ret": {"type": "Option<usize>", "relation": "ret' == (ret == SIZE_MAX ? None : Some(ret))"}}}}
    if requires:
        d["functions"]["push"]["requires"] = ["v != SIZE_MAX"]
    return d


def test_element_invariant():
    assert run(ELEM, elem_doc()).ok
    res = run(ELEM, elem_doc(requires=False))
    assert vcs(res) == ["VC8"], res.text()
    # without the element invariant, returning an element may be SIZE_MAX (None) where Some is passed
    d = elem_doc()
    d["structs"]["it"]["fields"]["data"] = "Vec<usize>"
    assert not run(ELEM, d).ok


def test_straight_line_facts():
    src = """
struct n { struct n *l; };
struct t { struct n *root; struct n *nil; };
void init(struct t *p, struct n *x) { p->nil = x; p->root = x; }
"""
    doc = {"structs": {"t": {"rust": "T", "fields": {"root": "Option<Box<N>>", "nil": "Box<N>"},
                             "relations": {"root": "root' == (root == nil ? None : Some(root))"}},
                       "n": {"rust": "N", "fields": {"l": "Option<Box<N>>"}}},
           "functions": {"init": {"params": {"p": "&mut T", "x": "Box<N>"}}}}
    assert run(src, doc).ok


def test_early_return_fact_same_block():
    src = """
struct node { int key; struct node *next; };
struct list { struct node *head; struct node *nil; };
int first(struct list *l) {
    if (l->head == l->nil) return 0;
    struct node *p = l->head;
    return p->key;
}
int first2(struct list *l) {
    if (l->head != l->nil) { l->head = l->head; }
    struct node *p = l->head;
    return p->key;
}
"""
    doc = list_doc()
    doc["functions"] = {"first": {"params": {"l": "&List"}, "ret": "i32", "locals": {"p": "&Node"}},
                        "first2": {"params": {"l": "&mut List"}, "ret": "i32", "locals": {"p": "&Node"}}}
    res = run(src, doc)
    # first: !(head == nil) holds after the early return; first2: no join after the if
    assert [c.function for c in res.conflicts] == ["first2"], res.text()


def test_stale_temporary_gives_no_fact():
    src = """
struct q { int a; int b; };
int f(struct q *x) { int t = x->a; x->a = 5; int u = t; return u; }
"""
    funcs = lower_source(src)
    from semadapt.mtypes.refine import Checker, FnCheck, Spec
    chk = Checker(Spec(funcs, {"functions": {}}, dict(funcs.structs), {}))
    fc = FnCheck(chk, funcs["f"])
    facts = []
    for s in funcs["f"].body:
        facts += chk.stmt_facts(fc, s)
    assert all("u" != t[2][1] or t[3] != ("field", ("var", "x"), "a", "q") for t, _ in facts)


# ------------------------------------------------------------------ slice views (design-sequences.md)

FIRST = """
int first(int *a, int n) { if (n > 0) return a[0]; return 0; }
int head(int *a, int n) { return first(a, n); }
"""


def view_doc(first_type="&[i32]", first_rel="v' == a[0..n]", head_type="&[i32]", head_rel="v' == a[0..n]"):
    g = lambda t, r: {"(a, n)": {"type": t, "name": "v", "relation": r, "invariant": "n >= 0"}}
    return {"functions": {"first": {"params": g(first_type, first_rel), "ret": "i32"},
                          "head": {"params": g(head_type, head_rel), "ret": "i32"}}}


def test_view_parse():
    v = RL.parse("v' == a[0..n]")
    assert isinstance(v, RL.View) and RL.show(v) == "v' == a[0..n]"
    assert RL.show(RL.parse("v' == (*data)[0..*length]")) == "v' == (*data)[0..*length]"
    assert RL.parse("a[0..n] == v'") == v
    for bad in ("a[0..n] == b", "a[0..n]", "v' != a[0..n]"):
        with pytest.raises(RL.RefineError):
            RL.parse(bad)


def test_view_correct_group_is_accepted():
    # without the view, nothing relates a[0] to v': "the result is not determined" (a false conflict)
    res = run(FIRST, view_doc())
    assert res.ok, res.text()
    res = run(FIRST, view_doc(first_rel="len(v') == n", head_rel="len(v') == n"))
    assert vcs(res) == ["VC3"]
    assert any("v' == a[0..n]" in n for n in res.notes)


def test_view_element_type_must_hold_the_c_elements():
    res = run(FIRST, view_doc(first_type="&[u8]"))
    assert vcs(res) == ["VC1"] and "u8 elements" in res.conflicts[0].message, res.text()


def test_view_length_is_checked_at_calls():
    # used to end in "internal error: TypeError" while describing the VC2 conflict
    res = run(FIRST, view_doc(first_rel="v' == a[0..n + 1]"))
    assert vcs(res) == ["VC2"] and not res.unsupported, res.text()
    assert "a = " in res.conflicts[0].message and "n = " in res.conflicts[0].message


def test_view_bounds_are_soft_notes():
    src = """
int sum(int *a, int n) { int s = 0; for (int i = 0; i < n; i++) s = a[i]; return s; }
int last_bad(int *a, int n) { return a[n]; }
int last_ok(int *a, int n) { if (n > 0) return a[n - 1]; return 0; }
"""
    g = {"(a, n)": {"type": "&[i32]", "name": "v", "relation": "v' == a[0..n]", "invariant": "n >= 0"}}
    doc = {"functions": {"sum": {"params": g, "ret": "i32", "locals": {"s": "i32", "i": "usize"}},
                         "last_bad": {"params": g, "ret": "i32"}, "last_ok": {"params": g, "ret": "i32"}}}
    res = run(src, doc)
    assert res.ok, res.text()
    assert len(res.notes) == 1 and res.notes[0].startswith("last_bad") and "a[n]" in res.notes[0]


def test_view_group_is_len_of_for_the_type_layer():
    out, notes = type_layer_doc(view_doc())
    assert out["functions"]["first"]["params"] == {"a": "&[i32]", "n": {"len_of": "a"}}
    # an offset or a computed length has no len_of form: the group stays with the refinement layer
    out, _ = type_layer_doc(view_doc(first_rel="v' == a[0..n + 1]"))
    assert out["functions"]["first"]["params"] == {}


def test_view_group_types_are_checked_at_calls():
    from semadapt.mtypes import check_proposal
    funcs = lower_source(FIRST)
    _, _, res, _, _ = check_proposal(funcs, view_doc())
    assert res.status == "accepted"
    _, js, res, _, _ = check_proposal(funcs, view_doc(first_type="Vec<i32>"))
    assert res.status == "rejected" and js["cores"], js     # a borrowed slice is no owned Vec


def test_unmodelled_statement_gives_no_fact():
    # a struct copy in a function with relations used to crash the walk (Remimu, mvptree)
    src = """
struct st { int a; };
int f(struct st *p, int x) { struct st q = *p; float g = 1.5f; return x; }
"""
    res = run(src, {"functions": {"f": {"params": {"p": "&St", "x": {"type": "Option<i32>",
                                  "relation": "x' == (x == -1 ? None : Some(x))"}},
                                  "ret": {"type": "Option<i32>", "relation": "ret' == (ret == -1 ? None : Some(ret))"}}}})
    assert res is not None

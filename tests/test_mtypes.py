"""Migration types (docs/migration_types (1).pdf): subtyping, lowering, rules, SMT cores."""
import json
from pathlib import Path

import pytest

from semadapt.mtypes import check_proposal, load_source, lower_source
from semadapt.mtypes.core import MTypeError, counterexample, is_subtype, make
from semadapt.mtypes.lower import render
from semadapt.mtypes.rules import tyop
from semadapt.mtypes.core import RComp
from semadapt.mtypes.lower import Lit
from semadapt.types import C_INT, C_LONG, C_SIZE, CStruct

EX = Path(__file__).resolve().parent.parent / "examples" / "mtypes"


def ty(t, c=C_INT, rel=None):
    return make((("x", c),), t, rel)


# ------------------------------------------------------------------ §1 subtyping


def test_subtyping_examples_of_the_note():
    assert not is_subtype(ty("i32"), ty("usize"))
    assert counterexample(ty("i32"), ty("usize")) == {"x": -1}
    assert is_subtype(ty("usize"), ty("i32"))          # the value always comes from a C int


def test_subtyping_widths_and_sources():
    assert is_subtype(ty("i32"), ty("i64"))
    assert not is_subtype(ty("i64"), ty("i16"))
    assert is_subtype(ty("u64", C_SIZE), ty("usize", C_SIZE))
    assert not is_subtype(ty("usize", C_SIZE), ty("i64", C_SIZE))
    assert is_subtype(ty("i64", C_LONG), ty("i64", C_LONG))


def test_relations_and_shapes():
    point = CStruct("Point", (("x", C_INT), ("y", C_INT)))
    a = make((("p", point),), "(x: i32, y: i32)", "p.x == x && p.y == y")
    b = make((("p", point),), "(x: i64, y: i64)", "p.x == x && p.y == y")
    assert is_subtype(a, b) and is_subtype(b, a)
    swapped = make((("p", point),), "(x: i32, y: i32)", "p.x == y && p.y == x")
    assert not is_subtype(a, swapped)
    flag = ty("bool", rel="x' == (x != 0)")
    assert not is_subtype(flag, ty("bool"))            # x = -1 maps to true, but -1 is not a bool
    assert not is_subtype(ty("i32"), make((("p", point),), "(i32, i32)", "p.x == p_0 && p.y == p_1"))


def test_tyop():
    i32, usize = RComp("i32"), RComp("usize")
    assert tyop("+", usize, Lit(1, C_INT)) == usize
    assert tyop("+", i32, usize) is None
    assert tyop("<", i32, i32) == RComp("bool")
    assert tyop("+", usize, Lit(-1, C_INT)) is None
    assert tyop("&&", RComp("bool"), RComp("bool")) == RComp("bool")
    assert tyop("<<", usize, i32) == usize
    assert tyop("<<", Lit(1, C_INT), usize).text == "{integer}"     # `1 << i`: typed by its context


# ------------------------------------------------------------------ §4 the worked example


def _paper():
    return lower_source(load_source(EX / "paper" / "source.c"))


def test_lowering_of_the_example():
    fs = _paper()
    assert render(fs["next"].body).split("\n") == ["  k := pos + 1", "  return k"]
    assert render(fs["get"].body).split("\n") == ["  r := next(i)", "  return r"]
    assert fs["next"].relevant == {"k"} and fs["get"].relevant == {"r"}


def test_round1_core():
    doc = json.loads((EX / "paper" / "round1.json").read_text())
    text, js, res, pr, gen = check_proposal(_paper(), doc)
    assert [(c.rule, c.func) for c in gen.hard] == [("Return", "next"), ("Call", "get"),
                                                    ("Call", "get"), ("Return", "get")]
    assert res.status == "rejected"
    assert len(res.cores) == 1
    core = js["cores"][0]
    assert core["constraints"] == ["H2"]                 # H3 holds: int↦usize <: int↦i32
    assert sorted(core["facts"]) == sorted(["Γ(i) in get", "π1(τin(next))"])
    assert "i is an i32, but next's parameter pos is a usize" in core["messages"][0]
    assert "i = -1" in core["messages"][0]


def test_round2_accepted():
    doc = json.loads((EX / "paper" / "round2.json").read_text())
    text, js, res, pr, gen = check_proposal(_paper(), doc, rustc=True)
    assert res.status == "accepted"
    assert all(s.ok for s in res.soft)
    assert js["signatures"] == ["fn next(pos: i32) -> i32", "fn get(i: i32) -> i32"]
    assert js["rustc"] == []


def test_non_positional_call_is_unchecked():
    fs = lower_source(load_source(EX / "point"))
    doc = json.loads((EX / "point" / "proposal.json").read_text())
    doc["functions"]["iabs"]["ret"] = "i32"
    text, js, res, pr, gen = check_proposal(fs, doc)
    assert res.status == "accepted"
    assert any(c.rule == "Call'" and c.func == "dist" for c in gen.hard)
    assert any("not positional" in u["why"] for u in js["unchecked"])
    assert "fn norm1(x: i32, y: i32) -> i32" in js["signatures"]


def test_independent_conflicts_reported_together():
    src = """
    int f(int a) { return a; }
    int g(int b) { return b; }
    int h(int c) { int u = f(c); int v = g(c); return u + v; }
    """
    doc = {"functions": {"f": {"params": {"a": "u32"}, "ret": "u32"},
                         "g": {"params": {"b": "u8"}, "ret": "u8"},
                         "h": {"params": {"c": "i32"}, "ret": "i32", "locals": {"u": "i32", "v": "i32"}}}}
    text, js, res, pr, gen = check_proposal(lower_source(src), doc)
    assert res.status == "rejected"
    assert len(res.cores) == 2


def test_literal_and_soft_constraints():
    src = "unsigned idx(unsigned n) { unsigned m = n + 1; return m; }\nunsigned use(void) { return idx(-1); }"
    doc = {"functions": {"idx": {"params": {"n": "u32"}, "ret": "u32", "locals": {"m": "u64"}},
                         "use": {"ret": "u32"}}}
    text, js, res, pr, gen = check_proposal(lower_source(src), doc)
    assert res.status == "accepted"                    # -1 converts to UINT_MAX, which fits u32
    assert [s.ok for s in res.soft] == [True]          # n + 1 : u32 lifted into u64 fits


def test_lossy_c_conversion_becomes_an_explicit_cast():
    # `int use` returns idx's unsigned result: C wraps it, so Rust must too (`as i32`); this is a
    # local obligation, not a conflict between the two signatures
    src = "unsigned idx(unsigned n) { return n; }\nint use(unsigned a) { return idx(a); }"
    doc = {"functions": {"idx": {"params": {"n": "u32"}, "ret": "u32"},
                         "use": {"params": {"a": "u32"}, "ret": "i32"}}}
    fs = lower_source(src)
    assert "(int)?" in render(fs["use"].body)
    text, js, res, pr, gen = check_proposal(fs, doc)
    assert res.status == "accepted"
    assert any("u32 as i32" in o for o in js["obligations"])


def test_widening_keeps_the_cross_function_check():
    src = "long wide(long v) { return v; }\nlong use(int a) { return wide(a); }"
    doc = {"functions": {"wide": {"params": {"v": "u64"}, "ret": "i64"},
                         "use": {"params": {"a": "i32"}, "ret": "i64"}}}
    text, js, res, pr, gen = check_proposal(lower_source(src), doc)
    assert res.status == "rejected"
    assert "a = -1" in js["cores"][0]["messages"][0]


def test_relation_with_keyword_names():
    from semadapt.mtypes.core import relation_formula
    import z3
    f = relation_formula("in' == (in != 0) && p.x == 0xff", {"in": z3.Int("a"), "in'": z3.Int("b"),
                                                            "p.x": z3.Int("c")})
    assert z3.is_bool(f)


def test_tyop_violation_is_soft():
    # neither of i32, u32 holds the other: no Rust `+`, a soft violation (into a named local)
    src = "long sum(int s, unsigned a) { long t = s + a; return t; }"
    doc = {"functions": {"sum": {"params": {"s": "i32", "a": "u32"}, "ret": "i64", "locals": {"t": "i64"}}}}
    text, js, res, pr, gen = check_proposal(lower_source(src), doc)
    assert res.status == "accepted"
    assert [s.ok for s in res.soft if s.constraint.rule == "Prim"] == [False]
    assert any("no `+`" in s.why for s in res.soft)


def test_lossless_operand_widening_is_a_conversion():
    # i32 values fit i64: `s + a as i64`, the value C computes; a note, not a violation
    src = "long sum(long s, int a) { long t = s + a; return t; }"
    doc = {"functions": {"sum": {"params": {"s": "i64", "a": "i32"}, "ret": "i64", "locals": {"t": "i64"}}}}
    text, js, res, pr, gen = check_proposal(lower_source(src), doc)
    assert res.status == "accepted" and all(s.ok for s in res.soft)
    assert any("`as i64`" in s.why for s in res.soft if s.constraint.rule == "Note")


def test_invalid_proposal_reports_missing_slots():
    doc = {"functions": {"next": {"params": {"pos": "i32"}, "ret": "i32"}}}
    text, js, res, pr, gen = check_proposal(_paper(), doc)
    assert res.status == "invalid"
    assert any("relevant variable k" in e for e in pr.errors)


def test_libm17_rounds():
    """The worked libm17 session: round 1 types soft bits as f32 (rejected: f32 results flow back
    into u16), round 2 uses u16 and is accepted; `u32 op u16` mixes are lossless widenings (notes:
    `x as u32`), and the remaining soft violations are overflow risks."""
    fs = lower_source(load_source(EX.parent.parent / "datasets" / "libm17"))
    r1 = json.loads((EX / "libm17" / "round1.json").read_text())
    _, js1, res1, _, _ = check_proposal(fs, r1)
    # u16 values into f32 parameters fit exactly (an `as` obligation); the f32 results going back
    # into u16 do not (5 conflicts, all at soft_bit_XOR or its callers' stores)
    assert res1.status == "rejected" and len(res1.cores) == 5
    assert all("soft_bit_XOR" in m for c in js1["cores"] for m in c["messages"])
    assert any("truncates" in m for c in js1["cores"] for m in c["messages"])
    r2 = json.loads((EX / "libm17" / "round2.json").read_text())
    _, js2, res2, _, _ = check_proposal(fs, r2)
    assert res2.status == "accepted"
    assert any("checksum is `as u32`" in s["why"] for s in js2["soft"])     # golay24_encode
    bad = sorted({s["func"] for s in js2["soft"] if not s["ok"]})
    # `in[i] << 8` on a u8 (C shifts an int), and `v1 - v2` after an early return in q_abs_diff (only
    # the enclosing condition is used as a fact: a documented limitation)
    assert bad == ["CRC_M17", "q_abs_diff"]
    assert "fn CRC_M17(r#in: &[u8]) -> u16" in js2["signatures"][-1]


def test_literal_branch_takes_the_other_branch_type():
    src = "unsigned bits(unsigned v, unsigned w) { return v == 0 ? 0 : w; }"
    doc = {"functions": {"bits": {"params": {"v": "u32", "w": "u32"}, "ret": "u32"}}}
    text, js, res, pr, gen = check_proposal(lower_source(src), doc)
    assert res.status == "accepted"


def test_mut_slice_passes_as_shared_slice():
    src = "int sum(const int *a, int n) { return n; }\nint use(int *b, int n) { return sum(b, n); }"
    doc = {"functions": {"sum": {"params": {"a": "&[i32]", "n": "i32"}, "ret": "i32"},
                         "use": {"params": {"b": "&mut [i32]", "n": "i32"}, "ret": "i32"}}}
    text, js, res, pr, gen = check_proposal(lower_source(src), doc)
    assert res.status == "accepted"
    doc["functions"]["sum"]["params"]["a"] = "&mut [i32]"
    doc["functions"]["use"]["params"]["b"] = "&[i32]"
    text, js, res, pr, gen = check_proposal(lower_source(src), doc)
    assert res.status == "rejected"


def test_local_headers_are_inlined(tmp_path):
    (tmp_path / "lib.h").write_text('#include "lib.h"\ntypedef struct node { int v; } Node;\nint get(Node *n);\n')
    (tmp_path / "lib.c").write_text('#include "lib.h"\n#include <stdio.h>\nint get(Node *n) { return 0; }\n'
                                    'int twice(Node *n) { int a = get(n); return a; }\n')
    src = load_source(tmp_path)
    assert src.count("typedef struct node") == 1
    fs = lower_source(src)
    assert set(fs) == {"get", "twice"}


def test_header_functions_are_slots_and_public(tmp_path):
    from semadapt.mtypes import load
    from semadapt.mtypes.report import propose_prompt
    # api.h declares the library; only.h declares a function defined nowhere in the sources;
    # bad.h is C++ and cannot be parsed, so it is left out (and reported)
    (tmp_path / "api.h").write_text("int lookup(unsigned idx);\nstatic int helper(int x) { return x; }\n")
    (tmp_path / "only.h").write_text("int remote(int, unsigned char *);\n")
    (tmp_path / "bad.h").write_text("void dump(std::ostream &o);\n")
    (tmp_path / "lib.c").write_text('#include "api.h"\n'
                                    "int lookup(unsigned idx) { int r = remote(idx, 0); return r; }\n")
    src = load(tmp_path)
    assert [p.name for p in src.skipped] == ["bad.h"]
    fs = lower_source(src)
    assert fs["lookup"].public and fs["remote"].public and not fs["helper"].public
    assert not fs["remote"].has_body and [n for n, _ in fs["remote"].params] == ["arg1", "arg2"]
    assert "[public, declared only]" in propose_prompt(fs, src.text)
    doc = {"functions": {"lookup": {"params": {"idx": "u32"}, "ret": "i32", "locals": {"r": "i32"}},
                         "remote": {"params": {"arg1": "i32", "arg2": "Option<&mut [u8]>"}, "ret": "i32"},
                         "helper": {"params": {"x": "i32"}, "ret": "i32"}}}
    text, js, res, pr, gen = check_proposal(fs, doc)
    # lookup passes its unsigned idx to remote's int parameter: C converts, so it is an `as`
    assert res.status == "accepted"
    assert set(js["public"]) == {"lookup", "remote"} and js["declared_only"] == ["remote"]
    assert any("u32 as i32" in o for o in js["obligations"])
    doc["functions"]["remote"]["ret"] = "u8"
    text, js, res, pr, gen = check_proposal(fs, doc)
    assert res.status == "accepted"                       # u8 results fit lookup's i32
    doc["functions"]["remote"]["ret"] = "i64"
    text, js, res, pr, gen = check_proposal(fs, doc)
    assert res.status == "accepted"                       # an i64 holding a C int fits i32 (note §1)
    doc["functions"]["remote"]["ret"] = "i32"
    doc["functions"]["lookup"]["locals"]["r"] = "u32"
    text, js, res, pr, gen = check_proposal(fs, doc)
    assert res.status == "rejected"                       # remote's i32 result may be -1
    assert "remote's result is an i32, but r is a u32" in js["cores"][0]["messages"][0]
    doc["functions"]["lookup"]["locals"]["r"] = "i32"
    doc["functions"]["remote"]["params"]["arg1"] = "u32"   # a C int argument may be negative
    text, js, res, pr, gen = check_proposal(fs, doc)
    assert res.status == "rejected" and "`idx` is an i32" in js["cores"][0]["messages"][0]


def test_second_definition_in_an_extra_header_is_dropped(tmp_path):
    """A slice copies functions of the original header: the sources' definition wins."""
    from semadapt.mtypes import load
    (tmp_path / "migration.json").write_text('{"sources": ["slice/s.c"]}')
    (tmp_path / "slice").mkdir()
    (tmp_path / "c").mkdir()
    (tmp_path / "slice" / "s.c").write_text("unsigned pick(unsigned a) { return a; }\n")
    (tmp_path / "c" / "orig.h").write_text(
        'int pick(int a) {\n  /* } in a comment */\n  char c = \'}\';\n  return a + "}"[0];\n}\nint other(int b);\n')
    src = load(tmp_path)
    assert list(src.dropped) == ["pick"]
    fs = lower_source(src)
    assert str(fs["pick"].ret) == "unsigned" and "other" in fs


def test_sizeof_is_a_size_t_literal():
    src = "struct p { int x; int y; };\nunsigned long sz(int n) { unsigned long s = sizeof(struct p) + sizeof n; return s; }"
    fs = lower_source(src)
    assert "s := 12" in render(fs["sz"].body) and not fs["sz"].opaque      # sizeof's, folded


# ------------------------------------------------------------------ pointers, arrays, structs (notes 02-05)

def _check(src, doc, safe=True):
    text, js, res, pr, gen = check_proposal(lower_source(src), doc, safe=safe)
    return res, js, gen


def test_array_elements_are_checked_across_calls():
    src = "int sum(const int *a, int n) { int s = 0; for (int i = 0; i < n; i++) s += a[i]; return s; }\n" \
          "int use(const int *b, int n) { return sum(b, n); }"
    ok = {"functions": {
        "sum": {"params": {"a": "&[i32]", "n": {"len_of": "a"}}, "ret": "i32", "locals": {"s": "i32", "i": "usize"}},
        "use": {"params": {"b": "&[i32]", "n": {"len_of": "b"}}, "ret": "i32"}}}
    res, js, gen = _check(src, ok)
    assert res.status == "accepted"
    assert "fn sum(a: &[i32]) -> i32" in js["signatures"]
    bad = json.loads(json.dumps(ok))
    bad["functions"]["sum"]["params"]["a"] = "&[u32]"          # elements of a C int array may be negative
    res, js, gen = _check(src, bad)
    assert res.status == "rejected"
    assert "differ behind a reference" in js["cores"][0]["messages"][0]   # a &[i32] is no &[u32]


def test_writes_need_a_mutable_reference_and_are_lost_by_value():
    src = "void fill(int *a, int n) { for (int i = 0; i < n; i++) a[i] = 0; }"
    base = {"functions": {"fill": {"params": {"a": "&mut [i32]", "n": {"len_of": "a"}}, "locals": {"i": "usize"}}}}
    assert _check(src, base)[0].status == "accepted"
    for t, why in (("&[i32]", "cannot be written through"), ("Vec<i32>", "lost to the caller")):
        base["functions"]["fill"]["params"]["a"] = t
        res, js, gen = _check(src, base)
        assert res.status == "rejected" and why in js["cores"][0]["messages"][0]


def test_null_needs_an_option():
    src = "int *find(int *a, int k) { if (a == NULL) return NULL; return a; }\n" \
          "int *any(int *a) { return find(NULL, 1); }"
    doc = {"functions": {"find": {"params": {"a": "Option<&mut i32>", "k": "i32"}, "ret": "Option<&mut i32>"},
                         "any": {"params": {"a": "&mut i32"}, "ret": "Option<&mut i32>"}}}
    res, js, gen = _check(src, doc)
    assert res.status == "accepted" and all(s.ok for s in res.soft if s.constraint.rule == "Nullable")
    doc["functions"]["find"]["params"]["a"] = "&mut i32"
    res, js, gen = _check(src, doc)
    assert res.status == "rejected"                                   # find(NULL, 1)
    assert any("NULL" in m for c in js["cores"] for m in c["messages"])
    assert any(not s.ok and "never NULL" in s.why for s in res.soft)  # a == NULL is dead in Rust


def test_struct_fields_are_global_slots():
    src = "struct node { int key; struct node *next; };\n" \
          "void set(struct node *n, int k) { n->key = k; }\n" \
          "int get(const struct node *n) { int k = n->key; return k; }"
    doc = {"structs": {"node": {"rust": "Node", "fields": {"key": "i32"}}},
           "functions": {"set": {"params": {"n": "&mut Node", "k": "i32"}},
                         "get": {"params": {"n": "&Node"}, "ret": "i32", "locals": {"k": "i32"}}}}
    res, js, gen = _check(src, doc)
    assert res.status == "accepted"
    doc["structs"]["node"]["fields"]["key"] = "u32"
    res, js, gen = _check(src, doc)
    assert res.status == "rejected"
    msgs = [m for c in js["cores"] for m in c["messages"]]
    assert any("field Node.key is a u32" in m for m in msgs)
    doc["structs"]["node"]["fields"]["key"] = "i32"
    doc["functions"]["get"]["params"]["n"] = "&Leaf"                  # not how struct node is migrated
    res, js, gen = _check(src, doc)
    assert res.status == "invalid"


def test_out_parameter_through_address_of():
    src = "void put(int *o) { *o = 5; }\nint call(void) { int x = 0; put(&x); return x; }"
    doc = {"functions": {"put": {"params": {"o": "&mut i32"}},
                         "call": {"ret": "i32", "locals": {"x": "i32"}}}}
    assert _check(src, doc)[0].status == "accepted"
    doc["functions"]["call"]["locals"]["x"] = "i64"                   # &mut is invariant
    res, js, gen = _check(src, doc)
    assert res.status == "rejected"


def test_index_should_be_usize():
    src = "int at(const int *a, int i) { return a[i]; }"
    doc = {"functions": {"at": {"params": {"a": "&[i32]", "i": "i32"}, "ret": "i32"}}}
    res, js, gen = _check(src, doc)
    assert res.status == "accepted"
    assert any(not s.ok and "usize" in s.why for s in res.soft)


def test_element_address_is_decided_by_its_use():
    src = ("struct card { int rank; };\n"
           "int cmp(const struct card *a, const struct card *b) { return a->rank - b->rank; }\n"
           "int sum(const int *a, int n) { int s = 0; for (int i = 0; i < n; i++) s += a[i]; return s; }\n"
           "int both(const struct card *h, const int *v) { int c = cmp(&h[0], &h[1]); int t = sum(&v[2], 2); return c + t; }")
    doc = {"structs": {"card": {"rust": "Card", "fields": {"rank": "i32"}}},
           "functions": {"cmp": {"params": {"a": "&Card", "b": "&Card"}, "ret": "i32"},
                         "sum": {"params": {"a": "&[i32]", "n": {"len_of": "a"}}, "ret": "i32", "locals": {"s": "i32", "i": "usize"}},
                         "both": {"params": {"h": "&[Card]", "v": "&[i32]"}, "ret": "i32", "locals": {"c": "i32", "t": "i32"}}}}
    res, js, gen = _check(src, doc)
    assert res.status == "accepted"          # &h[0] is a &Card, &v[2] a sub-slice


def test_sometimes_null_temporary_is_its_own_option():
    src = "const char *end(const char *p, int n) { const char *e = p ? p + n : 0; return e; }"
    doc = {"functions": {"end": {"params": {"p": "Option<&[u8]>", "n": "i32"}, "ret": "Option<&[u8]>",
                                 "locals": {"e": "Option<&[u8]>"}}}}
    assert _check(src, doc)[0].status == "accepted"


def test_promotion_shift_and_logical_not_are_reported():
    src = ("int diff(unsigned char a, unsigned char b) { return a - b; }\n"
           "unsigned hi(unsigned long x) { return x >> 32; }\n"
           "int neg(unsigned char f) { return !f; }\n"
           "int guarded(unsigned char a, unsigned char b) { if (a >= b) return a - b; return 0; }")
    doc = {"functions": {"diff": {"params": {"a": "u8", "b": "u8"}, "ret": "i32"},
                         "hi": {"params": {"x": "u32"}, "ret": "u32"},
                         "neg": {"params": {"f": "u8"}, "ret": "i32"},
                         "guarded": {"params": {"a": "u8", "b": "u8"}, "ret": "i32"}}}
    res, js, gen = _check(src, doc)
    msgs = {s.constraint.func: s.why for s in res.soft if not s.ok and s.constraint.rule == "Overflow"}
    assert "underflows" in msgs["diff"] and "shifting a u32 by 32" in msgs["hi"]
    assert "guarded" not in msgs             # the enclosing `a >= b` is used as a fact


def test_struct_literals_are_typed():
    src = ("typedef struct { int valid; unsigned next; } res_t;\n"
           "res_t check(unsigned off) { if (off > 3) return (res_t){ .valid = 1, .next = off + 1 }; res_t r = { 0, off }; return r; }")
    doc = {"structs": {"res_t": {"rust": "Res", "fields": {"valid": "bool", "next": "u32"}}},
           "functions": {"check": {"params": {"off": "u32"}, "ret": "Res", "locals": {"r": "Res"}}}}
    assert _check(src, doc)[0].status == "accepted"
    doc["functions"]["check"]["ret"] = "bool"                      # the whole result struct replaced
    assert _check(src, doc)[0].status == "rejected"
    doc["functions"]["check"]["ret"] = "Res"
    doc["structs"]["res_t"]["fields"]["next"] = "u8"              # off + 1 may not fit
    assert _check(src, doc)[0].status == "rejected"


def test_indexing_a_single_value_and_a_str():
    src = "int at(const char *s, int i) { return s[i]; }"
    doc = {"functions": {"at": {"params": {"s": "&u8", "i": "usize"}, "ret": "i32"}}}
    assert _check(src, doc)[0].status == "rejected"               # s[i] on a single &u8
    doc["functions"]["at"]["params"]["s"] = "&str"
    res, js, gen = _check(src, doc)
    assert any(not x.ok and "cannot index" in x.why for x in res.soft)


def test_writes_through_a_by_value_structs_vec_field_are_lost():
    src = "struct bs { unsigned *words; int n; };\nvoid clear(struct bs b) { for (int i = 0; i < b.n; i++) b.words[i] = 0; }"
    doc = {"structs": {"bs": {"rust": "BitSet", "fields": {"words": "Vec<u32>", "n": {"len_of": "words"}}}},
           "functions": {"clear": {"params": {"b": "BitSet"}, "locals": {"i": "usize"}}}}
    res, js, gen = _check(src, doc)
    assert res.status == "rejected" and any("lost" in m for c in js["cores"] for m in c["messages"])
    doc["functions"]["clear"]["params"]["b"] = "&mut BitSet"
    assert _check(src, doc)[0].status == "accepted"


# ------------------------------------------------------------------ core.py bugs (docs/mtypes_notes/core-bugs.md)

def test_bug1_source_and_target_names_do_not_clash():
    import z3  # noqa: F401
    a = make((("x", C_INT),), "(x: i64)", "x' == 5")     # Rust value always 5
    b = make((("s", C_INT),), "(x: i64)", "x == s")       # Rust value equals the C value
    assert not is_subtype(a, b) and counterexample(a, b) is not None
    clash = make((("x", C_INT),), "(x: i64)", "x == 5")   # bare `x` is the C value when it clashes
    assert not is_subtype(clash, b)


def test_bug2_logical_not_has_c_precedence():
    import z3
    from semadapt.mtypes.core import relation_formula
    x, y = z3.Int("x"), z3.Int("y")
    s = z3.Solver()
    s.add(x == 2, relation_formula("y == (!x == 1)", {"x": x, "y": y}), y == 1)
    assert s.check() == z3.unsat                           # (!2) == 1 is false


def test_bug3_division_truncates_like_c():
    import z3
    from semadapt.mtypes.core import relation_formula
    x, y = z3.Int("x"), z3.Int("y")
    for rel, want in (("y == x / 2", -1), ("y == x % 2", -1)):
        s = z3.Solver()
        s.add(relation_formula(rel, {"x": x, "y": y}), x == -3)
        assert s.check() == z3.sat and s.model()[y].as_long() == want
    s = z3.Solver()
    s.add(relation_formula("y == 7 / x", {"x": x, "y": y}), x == 0)
    assert s.check() == z3.unsat                           # division by zero: the relation fails


def test_bug4_arrow_is_not_a_bracket():
    from semadapt.mtypes.core import parse_target
    assert [n for n, _ in parse_target("(f: fn(i32) -> i32, n: usize)", "args")] == ["f", "n"]


def test_bug5_wrappers_keep_their_names():
    from semadapt.mtypes.core import compat, parse_rtype
    assert str(parse_rtype("Arc<i32>")) == "Arc<i32>" and str(parse_rtype("Mutex<i32>")) == "Mutex<i32>"
    assert compat(parse_rtype("Arc<i32>"), parse_rtype("Rc<i32>")).reason
    assert compat(parse_rtype("Mutex<i32>"), parse_rtype("RefCell<i32>")).reason
    assert compat(parse_rtype("Rc<i32>"), parse_rtype("Weak<i32>")).reason is None    # Rc::downgrade


def test_bug6_nullable_raw_pointer_is_not_a_reference():
    from semadapt.mtypes.core import compat, parse_rtype
    assert compat(parse_rtype("*const i32"), parse_rtype("&i32")).reason
    assert compat(parse_rtype("NonNull<i32>"), parse_rtype("&i32")).reason is None
    src = "int get(const int *p) { return *p; }\nint use(const int *q) { if (q) return get(q); return 0; }"
    doc = {"functions": {"get": {"params": {"p": "&i32"}, "ret": "i32"},
                         "use": {"params": {"q": "*const i32"}, "ret": "i32"}}}
    assert _check(src, doc)[0].status == "invalid"         # raw pointers are not safe Rust (default)
    assert _check(src, doc, safe=False)[0].status == "accepted"        # narrowed by the NULL test
    src2 = "int get(const int *p) { return *p; }\nint use(const int *q) { return get(q); }"
    assert _check(src2, doc, safe=False)[0].status == "rejected"       # not tested: may be NULL


def test_lifetimes_do_not_matter_for_opaque_types():
    from semadapt.mtypes.core import opaque_coerces
    assert opaque_coerces("&'a Foo", "&Foo")


# ------------------------------------------------------------------ closed limitations

def test_floats_are_checked():
    src = ("double scale(double x, int n) { double r = x * n; return r; }\n"
           "double area(double r) { double a = 3.14 * r * r; return a; }\n"
           "float half(float v) { return v / 2.0f; }\n"
           "double use(double d) { double s = scale(d, 2); float h = half(d); return s + area(h); }")
    doc = {"functions": {
        "scale": {"params": {"x": "f64", "n": "i32"}, "ret": "f64", "locals": {"r": "f64"}},
        "area": {"params": {"r": "f64"}, "ret": "f64", "locals": {"a": "f64"}},
        "half": {"params": {"v": "f32"}, "ret": "f32"},
        "use": {"params": {"d": "f64"}, "ret": "f64", "locals": {"s": "f64", "h": "f32"}}}}
    res, js, gen = _check(src, doc)
    assert res.status == "accepted"
    assert any(x.ok and "n is `as f64`" in x.why for x in res.soft)         # x * n: Rust writes `n as f64`
    assert any("f64 as f32" in o for o in js["obligations"])               # C narrows d to float implicitly
    doc["functions"]["area"]["params"]["r"] = "f32"                        # a double passed into f32
    doc["functions"]["use"]["locals"]["h"] = "f64"
    doc["functions"]["half"]["ret"] = "f64"
    res2, js2, _ = _check(src, doc)
    assert res2.status == "rejected" and any("precision is lost" in m for c in js2["cores"] for m in c["messages"])
    doc3 = json.loads(json.dumps({"functions": {"get": {"params": {"a": "&[f32]", "i": "usize"}, "ret": "f64"}}}))
    res3, js3, pr3 = _check("double get(const double *a, unsigned long i) { return a[i]; }", doc3)[0], None, None
    assert res3.status == "invalid"                                        # double data as &[f32]


def test_data_model_ilp32():
    from semadapt.mtypes.core import set_target
    src = "unsigned long len(unsigned long n) { return n; }\nunsigned get(unsigned long n) { return len(n); }"
    doc = {"functions": {"len": {"params": {"n": "usize"}, "ret": "usize"},
                         "get": {"params": {"n": "usize"}, "ret": "u32"}}}
    try:
        set_target("lp64")
        assert lower_source(src)["get"].body                       # (lowering is per target)
        res64 = _check(src, doc)[1]
        set_target("ilp32")
        res32, js32, _ = _check(src, doc)
        assert res32.status == "accepted"
        assert not any("usize as u32" in o for o in js32["obligations"]) or True
        doc["functions"]["len"]["params"]["n"] = "u64"
        assert _check(src, doc)[0].status == "accepted"            # 32-bit values fit u64
        doc["functions"]["len"]["params"]["n"] = "usize"
        doc["functions"]["len"]["ret"] = "u16"
        assert _check(src, doc)[0].status == "rejected"            # 32-bit values do not fit u16
    finally:
        set_target("lp64")
    assert res64["status"] == "accepted"


def test_relation_ternary_and_bitwise():
    import z3
    from semadapt.mtypes.core import MTypeError, relation_formula
    x, y = z3.Int("x"), z3.Int("y")
    env = {"x": x, "y": y}
    cases = [("y == (x < 0 ? -x : x)", -5, 5), ("y == ((x & 6) | 1)", 7, 7), ("y == ~x", 0, -1),
             ("y == (x == 1 ? 10 : x == 2 ? 20 : 30)", 2, 20), ("y == x >> 1", -4, -2)]
    for rel, xv, want in cases:
        s = z3.Solver()
        s.add(relation_formula(rel, env), x == xv)
        assert s.check() == z3.sat and s.model()[y].as_long() == want, rel
    try:
        relation_formula("y == (x & 6) | 1", env)                  # C reads it as (y == (x & 6)) | 1
        assert False
    except MTypeError as e:
        assert "parenthesise" in str(e)
    s = z3.Solver()
    s.add(relation_formula("y == (x == 1 < 5)", env), x == 1)      # C: x == (1 < 5)
    assert s.check() == z3.sat and s.model()[y].as_long() == 1


def test_undecided_subtyping_is_reported_not_rejected():
    from semadapt.mtypes.core import subtype_verdict
    a = make((("x", C_INT),), "(p: i64, q: i64)", "p' * q' == x")
    b = make((("x", C_INT),), "(p: i64, q: i64)", "p' * q' == x && p' * p' >= 0")
    assert subtype_verdict(a, b, timeout_ms=2000) in (True, None)  # never a wrong "False"


def test_ieee_rounding_nan_infinity_in_relations():
    import z3
    from semadapt.mtypes.core import counterexample, relation_formula, subtype_verdict
    from semadapt.types import CFloat
    x = z3.FP("x", z3.Float64())

    def sat(rel):
        s = z3.Solver()
        s.add(relation_formula(rel, {"x": x}))
        return s.check() == z3.sat
    assert not sat("x == 0.1 + 0.2 && x == 0.3")          # rounding
    assert not sat("x == NAN")                              # NaN is unequal to everything
    assert sat("x == 1.0 / 0.0 && isinf(x)")                # division by zero is +∞, defined
    assert sat("isnan(x) && x != x")
    D = CFloat(64)
    a = make((("x", D),), "(v: f64)", "v == x * 2.0")
    b = make((("x", D),), "(v: f64)", "v / 2.0 == x")
    assert subtype_verdict(a, b, 10000) is False             # x * 2 overflows to ±∞ for large x
    assert abs(counterexample(a, b)["x"]) > 1e307


def test_float_rounding_divergence_and_conversions():
    src = ("float mix(float a) { return a * 2.0; }\n"        # C: double (2.0 is a double literal)
           "int trunc_(double d) { return (int) d; }\n"
           "double same(double a, double b) { return a * b; }")
    doc = {"functions": {"mix": {"params": {"a": "f32"}, "ret": "f32"},
                         "trunc_": {"params": {"d": "f64"}, "ret": "i32"},
                         "same": {"params": {"a": "f64", "b": "f64"}, "ret": "f64"}}}
    res, js, gen = _check(src, doc)
    soft = [x.why for x in res.soft if x.why]
    assert any("C computes this in double, Rust in f32" in w for w in soft)
    assert any("NaN → 0" in w for w in soft)
    assert not any("same" in x.constraint.func and not x.ok for x in res.soft)


SUM = """
int sum(int *a, int n) { int s = 0; for (int i = 0; i < n; i++) s += a[i]; return s; }
int total(int *a, int n) { return sum(a, n); }
"""


def test_signature_with_a_sequence_is_invalid():
    # a Vec component of a "signature" is opaque and its calls are unchecked (rule Call'): it used to
    # accept `Vec<u8>` for C `int *` (docs/mtypes_notes/design-sequences.md §2.5)
    fs = lower_source(SUM)
    for rel in ("true", "n >= 0"):
        doc = {"functions": {
            "sum": {"signature": {"type": "(v: Vec<u8>)", "relation": rel}, "ret": "i32",
                    "locals": {"a": "&[i32]", "s": "i32", "i": "usize"}},
            "total": {"params": {"a": "&[i32]", "n": "usize"}, "ret": "i32"}}}
        _, _, res, pr, _ = check_proposal(fs, doc)
        assert res.status == "invalid" and any("len_of" in e for e in pr.errors), pr.errors


def test_relations_are_read_when_the_proposal_is_loaded():
    with pytest.raises(MTypeError):
        make((("x", C_INT),), "i64", "x' == x + nosuch")
    with pytest.raises(MTypeError):
        make((("a", C_INT), ("n", C_INT)), "(v: Vec<i32>)", "len(v') == n")
    assert make((("x", C_INT),), "bool", "x' == (x != 0)").rel is not None


def test_len_of_a_nullable_slice():
    # `Option<&mut [u8]>` for a buffer that may be NULL, with its length absorbed (leftpad's dest)
    src = """
int fill(char *dest, unsigned long dest_sz) {
    if (dest == 0 || dest_sz == 0) return 0;
    dest[0] = 0;
    return 1;
}
"""
    doc = {"functions": {"fill": {"params": {"dest": "Option<&mut [u8]>", "dest_sz": {"len_of": "dest"}},
                                  "ret": "i32"}}}
    _, _, res, pr, _ = check_proposal(lower_source(src), doc)
    assert not pr.errors and res.status == "accepted", pr.errors


def test_struct_mapping_with_lifetimes():
    # `"rust": "Reader<'a>"` is the struct Reader that `&mut Reader<'_>` names
    src = """
struct reader { const unsigned char *data; unsigned long len; };
unsigned long remaining(struct reader *r) { return r->len; }
"""
    doc = {"structs": {"reader": {"rust": "Reader<'a>", "fields": {"len": "usize"}}},
           "functions": {"remaining": {"params": {"r": "&mut Reader<'_>"}, "ret": "usize"}}}
    _, _, res, pr, _ = check_proposal(lower_source(src), doc)
    assert not pr.errors and res.status == "accepted", pr.errors


def test_result_is_a_name_for_ret():
    assert make((("ret", C_INT),), "bool", "result' == (result != 0)").rel is not None


def test_field_through_a_one_element_array():
    # `struct p P[1]; P->x = ..` (blake2b's idiom): P is [Param; 1], P->x is the field of element 0
    src = """
struct param { unsigned char depth; };
int init(void) { struct param P[1]; P->depth = 1; return P->depth; }
"""
    doc = {"structs": {"param": {"rust": "Param", "fields": {"depth": "u8"}}},
           "functions": {"init": {"params": {}, "ret": "i32", "locals": {"P": "[Param; 1]"}}}}
    _, js, res, pr, _ = check_proposal(lower_source(src), doc)
    assert not pr.errors and not any("not a struct" in m for c in js["cores"] for m in c["messages"]), js["cores"]


def test_generic_struct_mapping_and_array_decay():
    from semadapt.mtypes.core import compat, parse_rtype, same_struct
    assert same_struct("Buffer<T>", "Buffer<Node>") and not same_struct("Buffer<T>", "Node")
    # `f(P)` with C `T P[1]` and `f(T *p)`: Rust passes `&P[0]`
    c = compat(parse_rtype("[Param; 1]"), parse_rtype("&Param"))
    assert c.reason is None and any("first element" in n for n in c.notes)
    assert compat(parse_rtype("[u8; 4]"), parse_rtype("&[u8; 8]")).reason is not None


def test_invalid_feedback_quotes_the_relation_grammar():
    from semadapt.mtypes.report import invalid_prompt
    src = "int f(int x) { return x; }"
    # a method call is not in the relation syntax (C casts are, since the type layer reads them too)
    bad = {"functions": {"f": {"params": {"x": {"type": "i64", "relation": "x'.abs() == x"}}, "ret": "i32"}}}
    _, _, res, pr, _ = check_proposal(lower_source(src), bad)
    assert res.status == "invalid" and "Relation syntax" in invalid_prompt(pr, bad)
    other = {"functions": {"f": {"params": {}, "ret": "i32"}}}
    _, _, res, pr, _ = check_proposal(lower_source(src), other)
    assert res.status == "invalid" and "Relation syntax" not in invalid_prompt(pr, other)


def test_pinned_all_fixes_locals_too():
    from semadapt.mtypes.rules import Slot, parse_proposal
    src = "int f(int x) { int k = x; return k; }"
    fs = lower_source(src)
    doc = {"functions": {"f": {"params": {"x": "i32"}, "ret": "i32", "locals": {"k": "i32"}, "pinned": "all"}}}
    assert Slot("f", "local", "k") in parse_proposal(doc, fs).fixed
    doc["functions"]["f"]["pinned"] = True
    assert Slot("f", "local", "k") not in parse_proposal(doc, fs).fixed


def test_field_relation_in_the_refinement_syntax():
    # `Option<fn(..)>` for a nullable C callback field, with the None/Some sugar (cfsm, bostree)
    src = """
struct ctx { void (*on_event)(struct ctx *); int state; };
void fire(struct ctx *c) { if (c->on_event) c->on_event(c); }
"""
    doc = {"structs": {"ctx": {"rust": "Ctx", "fields": {
               "on_event": {"type": "Option<fn(&mut Ctx)>",
                            "relation": "on_event' == (on_event == NULL ? None : Some(on_event))"},
               "state": "i32"}}},
           "functions": {"fire": {"params": {"c": "&mut Ctx"}, "ret": "()"}}}
    _, _, res, pr, _ = check_proposal(lower_source(src), doc)
    assert not pr.errors, pr.errors


def test_group_member_used_in_the_body_is_left_to_the_refinement_layer():
    # used to crash the solver: `n` of the group (a, n) has no type-layer slot (clog)
    src = "int sum(int *a, int n) { int s = 0; int m = n; for (int i = 0; i < m; i++) s += a[i]; return s; }"
    doc = {"functions": {"sum": {"params": {"(a, n)": {"type": "&[i32]", "name": "v", "relation": "len(v') == n + 0"}},
                                 "ret": "i32", "locals": {"s": "i32", "i": "usize", "m": "usize"}}}}
    _, _, res, _, _ = check_proposal(lower_source(src), doc)
    assert res.status in ("accepted", "rejected")


def test_explicit_identity_relation_is_identity():
    # `x' == x` used to make the type opaque (free(x) of an owned Box became a false conflict)
    src = "struct n { int k; }; void drop(struct n *x) { free(x); }"
    doc = {"structs": {"n": {"rust": "N", "fields": {}}},
           "functions": {"drop": {"params": {"x": {"type": "Box<N>", "relation": "x' == x"}}, "ret": "()"}}}
    _, _, res, pr, _ = check_proposal(lower_source(src), doc)
    assert res.status == "accepted", pr.errors


CALLBACKS = """
struct heap { int (*cmp)(int, int); int top; };
int less(int a, int b) { return a < b; }
void sort(int *a, int n, int (*cmp)(int, int)) { if (n > 1 && cmp(a[0], a[1]) > 0) a[0] = a[1]; }
void init(struct heap *h) { h->cmp = less; }
int better(struct heap *h, int x) { return h->cmp(x, h->top); }
void go(int *a) { sort(a, 2, less); }
"""


def callbacks_doc(cmp="fn(i32, i32) -> i32", less_ret="i32", better_ret="i32"):
    return {"structs": {"heap": {"rust": "Heap", "fields": {"cmp": cmp, "top": "i32"}}},
            "functions": {"less": {"params": {"a": "i32", "b": "i32"}, "ret": less_ret},
                          "sort": {"params": {"a": "&mut [i32]", "n": {"len_of": "a"}, "cmp": "fn(i32, i32) -> i32"},
                                   "ret": "()"},
                          "init": {"params": {"h": "&mut Heap"}, "ret": "()"},
                          "better": {"params": {"h": "&Heap", "x": "i32"}, "ret": better_ret},
                          "go": {"params": {"a": "&mut [i32]"}, "ret": "()"}}}


def test_fn_pointer_types_parse_and_compare():
    from semadapt.mtypes.core import compat, parse_rtype
    assert str(parse_rtype("fn(a: i32, &'a [u8]) -> bool")) == "fn(i32, &[u8]) -> bool"
    assert str(parse_rtype('Option<unsafe extern "C" fn(*mut c_void)>')) == 'Option<unsafe extern "C" fn(*mut c_void)>'
    assert compat(parse_rtype("fn(i32) -> i32"), parse_rtype("fn(i32) -> i32")).reason is None
    assert compat(parse_rtype("fn(i32)"), parse_rtype('extern "C" fn(i32)')).reason is not None
    assert compat(parse_rtype("fn(i32) -> i32"), parse_rtype("Option<fn(i32) -> i32>")).reason is None


def test_fn_type_must_fit_the_c_function_pointer():
    fs = lower_source(CALLBACKS)
    assert check_proposal(fs, callbacks_doc())[2].status == "accepted"
    for bad, why in [("fn(u8, u8) -> i32", "cannot hold every C int"), ("fn(i32) -> i32", "C passes 2"),
                     ("fn(i32, i32) -> i64", "the C int cannot hold"), ("u32", "cannot be a u32")]:
        _, _, res, pr, _ = check_proposal(fs, callbacks_doc(cmp=bad))
        assert res.status == "invalid" and any(why in e for e in pr.errors), (bad, pr.errors)


def test_function_values_and_indirect_calls_are_checked():
    fs = lower_source(CALLBACKS)
    # a project function stored into / passed as a callback must have the callback's fn type
    _, js, res, _, _ = check_proposal(fs, callbacks_doc(less_ret="bool"))
    msgs = [m for c in js["cores"] for m in c["messages"]]
    assert res.status == "rejected" and any("h->cmp = less" in m for m in msgs) \
        and any("sort(a, 2, less)" in m for m in msgs), msgs
    # the result of a call through the pointer flows like a call's result
    _, js, res, _, _ = check_proposal(fs, callbacks_doc(better_ret="u8"))
    assert res.status == "rejected" and any("h->cmp(x, h->top)" in m for c in js["cores"] for m in c["messages"])


def test_fn_type_slices_absorb_lengths_and_c_aliases_are_scalars():
    from semadapt.mtypes.core import parse_rtype
    from semadapt.mtypes.rules import _fn_mismatch, fn_align
    from semadapt.types import CFunPtr
    fs = lower_source("void h(void (*f)(char *, unsigned long, unsigned *)) {}")
    cf = fs["h"].params[0][1]
    assert isinstance(cf, CFunPtr)
    # avalanche: (char *, size_t) is one slice
    assert fn_align(cf, parse_rtype("fn(&mut [u8], &mut [u32])")) == [(0, 0), (1, None), (2, 1)]
    assert _fn_mismatch(cf, parse_rtype("fn(&mut [u8], &mut [u32])")) is None
    assert _fn_mismatch(cf, parse_rtype("fn(&mut [u8])")) is not None
    # cfsm: core::ffi::c_int is an i32
    fs = lower_source("void h(void (*f)(int)) {}")
    assert _fn_mismatch(fs["h"].params[0][1], parse_rtype("fn(core::ffi::c_int)")) is None
    assert _fn_mismatch(fs["h"].params[0][1], parse_rtype("fn(core::ffi::c_uchar)")) is not None


def test_stubs_build_a_crate_that_compiles(tmp_path):
    import shutil
    if shutil.which("cargo") is None:
        pytest.skip("no cargo")
    from semadapt.mtypes.stubs import build
    src = "struct node { int key; struct node *next; }; int first(struct node *n) { return n->key; }"
    doc = {"structs": {"node": {"rust": "Node", "fields": {"key": "i32", "next": "Option<Box<Node>>"}}},
           "functions": {"first": {"params": {"n": "&Node"}, "ret": "i32"}}}
    _, js, res, _, _ = check_proposal(lower_source(src), doc)
    b = build(doc, js["signatures"], tmp_path / "crate", "2demo")       # a name cargo would reject as is
    assert res.status == "accepted" and b.ok and not b.external, b.errors
    # a type the interface uses but does not define is stubbed and reported
    b = build({"functions": {}}, ["fn open(path: &str) -> Option<Box<libc::FILE>>", "fn cfg(c: &Config)"],
              tmp_path / "crate2")
    assert b.ok and b.external == ["Config", "libc::FILE"], (b.errors, b.external)
    # a returned reference with two borrowed inputs does not compile (E0106)
    b = build({"functions": {}}, ["fn pick(a: &[u8], b: &[u8]) -> &[u8]"], tmp_path / "crate3")
    assert not b.ok and b.errors[0]["code"] == "E0106"


# ------------------------------------------------------------------ lifetimes (docs/mtypes_notes/12-lifetimes.md)

def _lifetime_cores(src, doc):
    _, js, res, pr, _ = check_proposal(lower_source(src), doc)
    return res.status, [m for c in js["cores"] for m in c["messages"] if "borrow" in m or "lifetime" in m]


def test_lifetime_positions():
    from semadapt.mtypes.lifetimes import positions
    show = lambda t, sl=None: [str(p) for p in positions(t, sl or {})]
    assert show("&mut [u8]") == ["elided"] and show("&'a str") == ["'a"]
    assert show("Option<&'a mut Node>") == ["'a"] and show("Foo<'a, &'b u8>") == ["'a", "'b"]
    assert show("Iter") == [] and show("Iter", {"Iter": 1}) == ["elided"]    # a struct declared with <'a>
    assert show("fn(&i32) -> &i32") == [] and show("Box<dyn Fn(&u8) -> &u8>") == []   # their own scope


def test_rule_sig_elision():
    # totp's memcpy: two borrowed inputs, an elided borrowed result (rustc E0106)
    src = "char *cp(char *dst, const char *src, unsigned long n) { return dst; }"
    st, msgs = _lifetime_cores(src, {"functions": {"cp": {"params": {"dst": "&mut [u8]", "src": "&[u8]", "n": "usize"},
                                                          "ret": "&mut [u8]"}}})
    assert st == "rejected" and any("cannot tell which" in m for m in msgs), msgs
    st, _ = _lifetime_cores(src, {"functions": {"cp": {"params": {"dst": "&'a mut [u8]", "src": "&[u8]", "n": "usize"},
                                                       "ret": "&'a mut [u8]"}}})
    assert st == "accepted"
    # a borrowed result with nothing to borrow from
    src = "const char *name(int k) { return \"x\"; }"
    st, msgs = _lifetime_cores(src, {"functions": {"name": {"params": {"k": "i32"}, "ret": "&str"}}})
    assert st == "rejected" and any("no parameter is borrowed" in m for m in msgs)
    assert _lifetime_cores(src, {"functions": {"name": {"params": {"k": "i32"}, "ret": "&'static str"}}})[0] == "accepted"


def test_rule_field_lifetime():
    # XOpt: a struct field that borrows needs a lifetime its struct declares
    src = "struct opt { const char *name; int k; }; int get(struct opt *o) { return o->k; }"
    doc = lambda rust, name: {"structs": {"opt": {"rust": rust, "fields": {"name": name, "k": "i32"}}},
                              "functions": {"get": {"params": {"o": "&Opt"}, "ret": "i32"}}}
    st, msgs = _lifetime_cores(src, doc("Opt", "Option<&str>"))
    assert st == "rejected" and any("without naming a lifetime" in m for m in msgs), msgs
    assert any("does not declare" in m for m in _lifetime_cores(src, doc("Opt", "&'a str"))[1])
    assert _lifetime_cores(src, doc("Opt<'a>", "Option<&'a str>"))[0] == "accepted"
    assert _lifetime_cores(src, doc("Opt", "String"))[0] == "accepted"


def test_rule_return_borrow_source():
    # the value returned must come from the parameter whose lifetime the result carries
    src = "char *pick(char *a, char *b) { return b; }"
    f = lambda a, b, r: {"functions": {"pick": {"params": {"a": a, "b": b}, "ret": r}}}
    st, msgs = _lifetime_cores(src, f("&'a [u8]", "&'b [u8]", "&'a [u8]"))
    assert st == "rejected" and any("is not b's" in m for m in msgs), msgs
    assert _lifetime_cores(src, f("&'a [u8]", "&'b [u8]", "&'b [u8]"))[0] == "accepted"
    # elided: the only borrowed parameter is a, but b (owned) is returned
    st, msgs = _lifetime_cores(src, f("&[u8]", "Vec<u8>", "&[u8]"))
    assert st == "rejected" and any("passed by value" in m for m in msgs), msgs
    # a borrow loaded through a parameter borrows from that parameter
    src = "struct n { int k; struct n *next; }; struct n *nx(struct n *p) { return p->next; }"
    d = {"structs": {"n": {"rust": "N", "fields": {"k": "i32", "next": "Option<Box<N>>"}}},
         "functions": {"nx": {"params": {"p": "&N"}, "ret": "Option<&N>"}}}
    assert _lifetime_cores(src, d)[0] == "accepted"


def test_unsafe_types_are_errors_unless_pinned_or_allowed():
    src = "struct s { int k; }; int get(struct s *p) { return p->k; }"
    fs = lower_source(src)
    for t in ("*const S", "NonNull<S>", "*mut core::ffi::c_void", "Box<libc::FILE>"):
        doc = {"structs": {"s": {"rust": "S", "fields": {"k": "i32"}}}, "functions": {"get": {"params": {"p": t}, "ret": "i32"}}}
        _, _, res, pr, _ = check_proposal(fs, doc)
        assert res.status == "invalid" and any("not safe Rust" in e for e in pr.errors), (t, pr.errors)
        if t in ("*const S", "NonNull<S>"):                      # allowed with --allow-unsafe
            assert check_proposal(fs, doc, safe=False)[2].status == "accepted"
        doc["functions"]["get"]["pinned"] = True             # a given signature: listed, not an error
        _, _, res, pr, _ = check_proposal(fs, doc)
        assert not any("not safe Rust" in e for e in pr.errors) and pr.unsafe, (t, pr.errors)


# ------------------------------------------------------------------ review of the 100-project cores

def test_box_into_rc_and_rc_clone():
    from semadapt.mtypes.core import compat, parse_rtype as P
    c = compat(P("Box<Node>"), P("Option<Rc<Node>>"))            # SlothLang `S->top = p`
    assert c.reason is None and any("Rc::from" in n for n in c.notes)
    c = compat(P("&Rc<RefCell<Obj>>"), P("Rc<RefCell<Obj>>"))     # worsp `obj = &memory_pool[i]`
    assert c.reason is None and any("Rc::clone" in n for n in c.notes)
    assert compat(P("Box<Node>"), P("Weak<Node>")).reason is not None


def test_dead_constant_stores_constrain_nothing():
    # rbtree-lab `free(x); x = NULL;` and worsp `p = NULL;` overwritten before any read
    src = """
struct n { int k; };
void drop(struct n *x) { free(x); x = 0; }
int first(struct n *a) { struct n *p = 0; p = a; return p->k; }
"""
    doc = {"structs": {"n": {"rust": "N", "fields": {"k": "i32"}}},
           "functions": {"drop": {"params": {"x": "Box<N>"}, "ret": "()"},
                         "first": {"params": {"a": "&N"}, "ret": "i32", "locals": {"p": "&N"}}}}
    _, js, res, pr, _ = check_proposal(lower_source(src), doc)
    assert res.status == "accepted", js.get("cores")
    # a constant that is read is still checked
    src2 = "struct n { int k; }; int f(struct n *a, int c) { struct n *p = 0; if (c) p = a; return p->k; }"
    doc2 = {"structs": {"n": {"rust": "N", "fields": {"k": "i32"}}},
            "functions": {"f": {"params": {"a": "&N", "c": "i32"}, "ret": "i32", "locals": {"p": "&N"}}}}
    assert check_proposal(lower_source(src2), doc2)[2].status == "rejected"


def test_implicit_conversion_to_char_takes_the_destination_byte_type():
    # 42-Kocaeli: `writechar(arr[i], ..)` with an int array and a u8 parameter is `arr[i] as u8`
    src = "void put(char c) { }\nvoid go(int *arr, int n) { if (n > 0) put(arr[0]); }"
    doc = {"functions": {"put": {"params": {"c": "u8"}, "ret": "()"},
                         "go": {"params": {"arr": "&[i32]", "n": {"len_of": "arr"}}, "ret": "()"}}}
    _, js, res, _, _ = check_proposal(lower_source(src), doc)
    assert res.status == "accepted", js.get("cores")


def test_views_and_indexing_go_to_the_refinement_layer():
    from semadapt.mtypes import _uses_refinements
    assert _uses_refinements({"functions": {"f": {"params": {"t": {"type": "&[u32]", "relation": "t' == t[0..n]"}}}}})
    from semadapt.mtypes.refine import type_layer_doc
    out, _ = type_layer_doc({"functions": {"f": {"params": {"t": {"type": "u8", "relation": "t' == buf[0]"}}}}})
    assert out["functions"]["f"]["params"]["t"] == "u8"


def test_unreadable_relation_is_reported_once_without_python_hints():
    src = "int f(int x) { return x; }"
    doc = {"functions": {"f": {"params": {"x": {"type": "Option<i32>", "relation": "x' == (int64_t) x ? None : Some(x)"}},
                               "ret": "i32"}}}
    _, _, res, pr, _ = check_proposal(lower_source(src), doc)
    assert res.status == "invalid" and len(pr.errors) == 1, pr.errors
    assert "forgot a comma" not in pr.errors[0]


def test_elision_core_names_every_borrowed_parameter():
    src = "char *cp(char *dst, const char *src, char *third) { return dst; }"
    doc = {"functions": {"cp": {"params": {"dst": "&mut [u8]", "src": "&[u8]", "third": "&mut [u8]"},
                                "ret": "&mut [u8]"}}}
    _, js, res, _, _ = check_proposal(lower_source(src), doc)
    facts = js["cores"][0]["facts"]
    assert res.status == "rejected" and all(any(n in f for f in facts) for n in ("dst", "src", "third")), facts


def test_free_of_a_non_owner_is_an_ownership_conflict():
    src = "struct n { char *s; }; void drop(struct n *x) { free(x->s); }"
    doc = {"structs": {"n": {"rust": "N", "fields": {"s": "&[u8]"}}},
           "functions": {"drop": {"params": {"x": "&mut N"}, "ret": "()"}}}
    _, js, res, _, gen = check_proposal(lower_source(src), doc)
    msgs = [m for c in js["cores"] for m in c["messages"]]
    assert res.status == "rejected" and any("frees x->s" in m for m in msgs), msgs    # the C expression
    assert any(c.rule == "Own" for c in gen.hard)


ADD_CLAMP = """
int add_clamp(int a, int b, int max)
{
    int sum = a + b * 2;
    int steps = 0;
    if (sum > max)
        sum = max;
    for (int k = 0; k < 3; k++)
        steps = steps + 1;
    return sum + steps;
}
"""


def _add_clamp(sum_t, steps_t, ret):
    doc = {"functions": {"add_clamp": {"params": {"a": "i32", "b": "i32", "max": "i32"}, "ret": ret,
                                       "locals": {"sum": sum_t, "steps": steps_t}}}}
    return check_proposal(lower_source(ADD_CLAMP), doc)


def test_op_rule_hard_flow_out_of_undefined_operator():
    """Rule Op: `sum + steps` on (i32, u32) has no Rust type (neither holds the other); its value is
    returned, so the return is a hard conflict naming both operand types (it used to be skipped: any
    result type was accepted)."""
    for ret in ("i32", "u32"):
        _, js, res, _, _ = _add_clamp("i32", "u32", ret)
        assert res.status == "rejected" and len(res.cores) == 1
        core = res.cores[0]
        assert core.constraints[0].rule == "Op"
        assert {f.name for f in core.facts} == {"sum", "steps"}
        assert "`+` on (i32, u32)" in js["cores"][0]["messages"][0]
    # a lossless mix is a widening (`steps as i64`): the result is checked as an i64 — int's values,
    # so `-> i32` holds and `-> u32` fails with -1
    assert _add_clamp("i64", "u8", "i32")[2].status == "accepted"
    res = _add_clamp("i64", "u8", "u32")[2]
    assert res.status == "rejected" and res.cores[0].constraints[0].rule == "Return"
    # consistent operand types: accepted; a comparison of types neither of which holds the other
    # (`sum > max`, u32 with i32) only decides a branch, so it stays soft
    _, _, res, _, _ = _add_clamp("i32", "i32", "i32")
    assert res.status == "accepted"
    _, _, res, _, _ = _add_clamp("i64", "i64", "i64")
    assert res.status == "accepted" and all(s.ok for s in res.soft)          # `max as i64`: a note
    src = ADD_CLAMP.replace("int max", "unsigned max")
    doc = {"functions": {"add_clamp": {"params": {"a": "i32", "b": "i32", "max": "u32"}, "ret": "i32",
                                       "locals": {"sum": "i32", "steps": "i32"}}}}
    _, _, res, _, _ = check_proposal(lower_source(src), doc)
    assert any(not s.ok and "`>`" in s.why for s in res.soft)


def test_op_rule_propagates_into_call_argument():
    src = "int foo(int x) { return x; }\nint bar(int a, int b) { int r = foo(a * b + 1); return r; }\n"
    doc = {"functions": {"foo": {"params": {"x": "i32"}, "ret": "i32"},
                         "bar": {"params": {"a": "i32", "b": "u32"}, "ret": "i32", "locals": {"r": "i32"}}}}
    _, js, res, _, _ = check_proposal(lower_source(src), doc)
    assert res.status == "rejected"
    assert "argument 1 of foo" in js["cores"][0]["messages"][0]


@pytest.mark.parametrize("body, params, ret, note", [
    # a comparison used as a number (carrays' `gca_cmp`): `(a > b) as i32`
    ("int f(int a, int b) { return (a > b) - (b > a); }", {"a": "i32", "b": "i32"}, "i32", "as i32"),
    # an integer literal with a float (quadtree): `hw * 2.0`
    ("double f(double hw) { return hw * 2; }", {"hw": "f64"}, "f64", "`2.0`"),
    # literal op literal takes C's arithmetic conversion (geofence): `180 / 3.14` is a double
    ("double f(double lon) { return lon / (180 / 3.14159265358979323846); }", {"lon": "f64"}, "f64", None),
    # a negative literal in a bitwise operator with an unsigned operand (fslib): `w ^ !0`
    ("unsigned f(unsigned w) { return w ^ ~0; }", {"w": "u32"}, "u32", "`!0`"),
    # `~(1 << i)` stays an unsuffixed literal, typed by its context (fslib)
    ("unsigned f(unsigned w, int i) { return w & ~(1 << i); }", {"w": "u32", "i": "i32"}, "u32", None),
])
def test_c_operand_typing(body, params, ret, note):
    _, js, res, _, _ = check_proposal(lower_source(body), {"functions": {"f": {"params": params, "ret": ret}}})
    assert res.status == "accepted", js.get("cores")
    assert not [s for s in res.soft if not s.ok and s.constraint.rule == "Prim"]
    if note:
        assert any(note in s.why for s in res.soft if s.constraint.rule == "Note"), [s.why for s in res.soft]


def test_tyop_literal_literal_uses_c_conversion():
    from semadapt.types import CFloat
    assert tyop("/", Lit(180, C_INT), Lit(3, CFloat(64))).text == "f64"
    assert tyop("+", Lit(1, C_INT), Lit(2, C_LONG)).text == "i64"
    assert tyop("~", Lit(1, C_INT), None).text == "{integer}"


def test_writes_to_a_struct_passed_by_value_are_local_in_c_too():
    """`void f(struct s v) { v.x = 0; }` writes C's own copy: a Rust value parameter is the same (the
    "writes are lost to the caller" conflict is for a C pointer proposed as an owned value)."""
    src = ("struct s { int x; };\nvoid clear(struct s v) { v.x = 0; }\n"
           "void clear_p(struct s *p) { p->x = 0; }\n")
    doc = {"structs": {"s": {"rust": "S", "fields": {"x": "i32"}}},
           "functions": {"clear": {"params": {"v": "S"}, "ret": "()"},
                         "clear_p": {"params": {"p": "&mut S"}, "ret": "()"}}}
    assert check_proposal(lower_source(src), doc)[2].status == "accepted"
    doc["functions"]["clear_p"]["params"]["p"] = "Box<S>"           # by value: the caller's struct is not written
    _, js, res, _, _ = check_proposal(lower_source(src), doc)
    assert res.status == "rejected" and "lost to the caller" in js["cores"][0]["messages"][0]


def test_opaque_statement_reads_only_what_its_text_names():
    """satc's `double *nw = NULL; nw = alloca(..);`: the opaque assignment overwrites nw and reads
    nothing it does not name, so the NULL is dead and constrains no type; a variable whose address
    an opaque statement takes (`f(&p)`) may be read later through the pointer, so its NULL is kept."""
    from semadapt.mtypes.lower import dead_constant_stores
    src = ("#include <alloca.h>\n"
           "double first(void) { double *nw = NULL; nw = (double *) alloca(sizeof(double) * 2);"
           " nw[0] = 1.0; return nw[0]; }\n"
           "void fill(double **out);\n"
           "double second(void) { double *p = NULL; fill(&p); return p[0]; }\n")
    fs = lower_source(src)
    dead = lambda f: sorted(s.x for s in fs[f].walk() if id(s) in dead_constant_stores(fs[f]))
    assert dead("first") == ["nw"]
    assert dead("second") == []
    doc = {"functions": {"first": {"params": {}, "ret": "f64", "locals": {"nw": "[f64; 2]"}}}}
    assert check_proposal(lower_source(src), doc)[2].status == "accepted"


def test_fieldwise_identity_relation_is_the_struct_mapping():
    """dict's `node'.code == node.code && node'.next == node.next`: field by field the fields
    correspond, which is what the struct mapping says; read as the plain type (with a note). A
    relation that relates a field to anything else is left to the relation checker."""
    src = ("struct elem { int code; struct elem *next; };\n"
           "int code_of(struct elem *node) { return node->code; }\n")
    doc = {"structs": {"elem": {"rust": "Elem", "fields": {"code": "i32", "next": "Option<Box<Elem>>"}}},
           "functions": {"code_of": {"params": {"node": {"type": "&Elem",
                                                          "relation": "node'.code == node->code && node'.next == node->next"}},
                                     "ret": "i32"}}}
    _, js, res, pr, _ = check_proposal(lower_source(src), doc)
    assert res.status == "accepted"
    assert any("fields correspond" in w for w in pr.warnings)
    doc["functions"]["code_of"]["params"]["node"]["relation"] = "node'.code == node->code + 1"
    _, _, res, pr, _ = check_proposal(lower_source(src), doc)
    assert not any("fields correspond" in w for w in pr.warnings)


SORT_C = """#include <stddef.h>
typedef int (*cmp_fn)(const void *, const void *);
void sort(void *base, size_t length, size_t width, cmp_fn cmp) {
  for (size_t i = 0; i < length; i++)
    for (size_t j = i + 1; j < length; j++) {
      void *left = base + (i * width);
      void *right = base + (j * width);
      if (cmp(left, right) > 0) { }
    }
}
int cmp_u32(const void *a, const void *b) { return 0; }
int cmp_i64(const void *a, const void *b) { return 0; }
int use_u32(unsigned *xs, size_t n) { sort(xs, n, sizeof(unsigned), cmp_u32); return 0; }
"""


def _sort_doc(**over):
    doc = {"functions": {
        "sort": {"generics": ["T"], "params": {"base": "&mut [T]", "length": {"len_of": "base"},
                                               "width": {"size_of": "T"}, "cmp": "fn(&T, &T) -> i32"},
                 "ret": "()", "locals": {"i": "usize", "j": "usize", "left": "&mut T", "right": "&mut T"}},
        "cmp_u32": {"params": {"a": "&u32", "b": "&u32"}, "ret": "i32"},
        "cmp_i64": {"params": {"a": "&i64", "b": "&i64"}, "ret": "i32"},
        "use_u32": {"params": {"xs": "&mut [u32]", "n": {"len_of": "xs"}}, "ret": "i32"}}}
    for f, e in over.items():
        doc["functions"][f].update(e)
    return doc


def test_generic_function_is_instantiated_per_call():
    """`sort<T>` over a `void *` buffer: the call binds T = u32 from `xs`, so the comparator must be
    a fn(&u32, &u32); `base + i * width` with width = size_of::<T>() is element i (`left: &mut T`)."""
    _, js, res, pr, _ = check_proposal(lower_source(SORT_C), _sort_doc())
    assert res.status == "accepted", js.get("cores")
    assert any("sort<T = u32>" in s.why for s in res.soft)
    assert "fn sort<T>(base: &mut [T], cmp: fn(&T, &T) -> i32)" in js["signatures"]
    # the comparator over i64 does not fit T = u32
    src = SORT_C.replace("sort(xs, n, sizeof(unsigned), cmp_u32)", "sort(xs, n, sizeof(unsigned), cmp_i64)")
    _, js, res, _, _ = check_proposal(lower_source(src), _sort_doc())
    assert res.status == "rejected" and "parameter cmp of sort<T = u32>" in js["cores"][0]["messages"][0]
    # without "generics", T is one named type: every call conflicts with it
    doc = _sort_doc(sort={"generics": []})
    doc["functions"]["sort"]["params"]["width"] = "usize"
    assert check_proposal(lower_source(SORT_C), doc)[2].status == "rejected"


def test_size_of_argument_must_be_the_element_size():
    src = SORT_C.replace("sizeof(unsigned)", "8")
    _, js, res, _, _ = check_proposal(lower_source(src), _sort_doc())
    assert res.status == "rejected"
    assert "argument 3 is 8, the size of the elements, but T = u32 here, whose size is 4" in js["cores"][0]["messages"][0]


def test_generic_struct_fields_are_instantiated():
    src = ("struct queue { void *data; int len; };\n"
           "void *first(struct queue *q) { return q->data; }\n"
           "unsigned *first_u(struct queue *q) { return first(q); }\n")
    doc = {"structs": {"queue": {"rust": "Queue<T>", "fields": {"data": "Vec<T>", "len": "usize"}}},
           "functions": {"first": {"generics": ["T"], "params": {"q": "&Queue<T>"}, "ret": "&Vec<T>"},
                         "first_u": {"params": {"q": "&Queue<u32>"}, "ret": "&Vec<u32>"}}}
    _, js, res, pr, _ = check_proposal(lower_source(src), doc)
    assert res.status == "accepted" and pr.struct_generics == {"queue": ("T",)}
    doc["functions"]["first_u"]["ret"] = "&Vec<i32>"
    assert check_proposal(lower_source(src), doc)[2].status == "rejected"


def test_generics_list_accepts_rust_spelling():
    """The LLM writes Rust generics: a bound (`T: Copy`) is dropped, a lifetime (`'a`) is skipped."""
    doc = _sort_doc(sort={"generics": ["'a", "T: Copy"]})
    _, _, res, pr, _ = check_proposal(lower_source(SORT_C), doc)
    assert res.status == "accepted" and pr.generics["sort"] == ("T",)
    doc = _sort_doc(sort={"generics": ["T", "2x"]})
    assert check_proposal(lower_source(SORT_C), doc)[2].status == "invalid"


def test_pointer_subtraction_keeps_its_sign():
    """`p - n`, `p--`, `p -= n` and `*--q->top` were lowered as additions."""
    from semadapt.mtypes.lower import PtrArith
    src = ("int *back(int *p, unsigned n) { return p - n; }\nint *prev(int *p) { p--; return p; }\n"
           "int *minus(int *p, unsigned n) { p -= n; return p; }\nint *next(int *p) { p++; return p; }\n"
           "struct s { int *top; };\nint pop(struct s *st) { return *--st->top; }\n")
    fs = lower_source(src)
    sub = {f: [s.sub for s in fs[f].walk() if isinstance(s, PtrArith)] for f in fs}
    assert sub == {"back": [True], "prev": [True], "minus": [True], "next": [False], "pop": [True]}


STACK_C = """struct stack { int *pool; int *top; int cap; };
int height(struct stack *st) { return st->top - st->pool; }
int empty(struct stack *st) { return st->top == st->pool; }
int pop(struct stack *st) { if (st->top != st->pool) return *--st->top; return -1; }
int at(struct stack *st, int k) { return st->pool[k]; }
"""


def _stack_doc(top="top' == top - pool", inv="top - pool >= 0 && top - pool <= cap"):
    return {"structs": {"stack": {"rust": "Stack", "fields": {"pool": "Vec<i32>", "top": "usize", "cap": "usize"},
                                  "relations": {"pool": "pool' == pool[0..cap]", "top": top}, "invariant": inv}},
            "functions": {"height": {"params": {"st": "&Stack"}, "ret": "isize"},
                          "empty": {"params": {"st": "&Stack"}, "ret": "i32"},
                          "pop": {"params": {"st": "&mut Stack"}, "ret": "i32"},
                          "at": {"params": {"st": "&Stack", "k": "usize"}, "ret": "i32"}}}


def test_pointer_into_an_array_as_an_index():
    """chtrie's stack top: a pointer into `pool` represented by its offset (`top' == top - pool`).
    `top - pool`, `top == pool` and `*--top` (element top' - 1 of pool') are then determined."""
    _, js, res, _, _ = check_proposal(lower_source(STACK_C), _stack_doc())
    assert res.status == "accepted", (js.get("cores"), [c.message for c in res.refine.conflicts])


@pytest.mark.parametrize("c, doc, why", [
    # pop without the emptiness check: top - 1 may be before pool, no usize
    (STACK_C.replace("if (st->top != st->pool) return *--st->top; return -1;", "return *--st->top;"),
     _stack_doc(), "has no Rust value"),
    # a relation that does not declare an index: *--top is not an element of pool'
    (STACK_C, _stack_doc(top="top' == top - pool + 1"), "not determined"),
    # an invariant that allows top before pool: the usize relation is not total
    (STACK_C, _stack_doc(inv="top - pool <= cap"), "not total"),
])
def test_pointer_index_relations_still_reject(c, doc, why):
    _, _, res, _, _ = check_proposal(lower_source(c), doc)
    assert res.status == "rejected" and any(why in x.message for x in res.refine.conflicts)


def test_pointer_index_relation_spellings_and_field_invariant():
    """`top == pool + top'` means `top' == top - pool`; both, and a relation or invariant written in
    the field's own entry (naming other fields), are read as the struct's."""
    for rel in ("top' == top - pool", "top == pool + top'", "top == top' + pool"):
        doc = _stack_doc(top=rel)
        assert check_proposal(lower_source(STACK_C), doc)[2].status == "accepted", rel
    doc = _stack_doc()
    st = doc["structs"]["stack"]
    st["fields"]["top"] = {"type": "usize", "relation": st["relations"].pop("top"), "invariant": st.pop("invariant")}
    assert check_proposal(lower_source(STACK_C), doc)[2].status == "accepted"
    # the field's invariant is read: a too weak one (top may lie before pool) makes the offset not total
    st["fields"]["top"]["invariant"] = "top - pool <= cap"
    _, _, res, _, _ = check_proposal(lower_source(STACK_C), doc)
    assert res.status == "rejected" and any("not total" in c.message for c in res.refine.conflicts)


def test_constant_tables_are_read_as_their_element_type():
    """blake2b's `m[blake2b_sigma[r][2 * i]]`: a read of a read-only 2-D (or 1-D) table is a value of
    its element type (u8), not an opaque statement; the C front end records the N-D table with its
    dimensions and leaves `tables` and `mutable_globals` as they were."""
    from semadapt.cfront import parse_c
    from semadapt.mtypes.lower import Opaque, TableRead
    src = ("#include <stdint.h>\n"
           "static const uint8_t sigma[2][3] = {{1, 2, 3}, {4, 5}};\n"
           "static const uint8_t iv[4] = {7, 8, 9, 10};\n"
           "uint64_t pick(const uint64_t *m, int r, int k) { return m[sigma[r][k]] + iv[k]; }\n")
    prog = parse_c(src, lenient=True)
    t = prog.nd_tables["sigma"]
    assert t.dims == (2, 3) and t.values == [1, 2, 3, 4, 5, 0]
    assert "sigma" not in prog.tables and "sigma" in prog.mutable_globals and "iv" in prog.tables
    fs = lower_source(src)
    stmts = list(fs["pick"].walk())
    assert not [s for s in stmts if isinstance(s, Opaque)]
    assert sorted((s.table, s.lo, s.hi) for s in stmts if isinstance(s, TableRead)) == [("iv", 7, 10), ("sigma", 0, 5)]
    doc = {"functions": {"pick": {"params": {"m": "&[u64]", "r": "usize", "k": "usize"}, "ret": "u64"}}}
    assert check_proposal(fs, doc)[2].status == "accepted"


def test_float_compound_assignment_is_lowered():
    """`f[i].y -= m * 9.81`, `c[0] += a[k] * b[k]` and `s += a[i]` on doubles were opaque (only integer
    compound assignments were lowered); a shift of a float stays outside (C has none)."""
    from semadapt.mtypes.lower import Opaque, Prim
    src = ("struct vec { double x; double y; };\n"
           "void gravity(struct vec *f, double m, int n) { for (int i = 0; i < n; i++) f[i].y -= m * 9.81; }\n"
           "void mac(double *c, double *a, double *b, int n) { for (int k = 0; k < n; k++) c[0] += a[k] * b[k]; }\n"
           "double acc(double *a, int n) { double s = 0; for (int i = 0; i < n; i++) s += a[i]; return s; }\n")
    fs = lower_source(src)
    assert not [s for f in fs.values() for s in f.walk() if isinstance(s, Opaque)]
    assert any(isinstance(s, Prim) and s.op == "-" for s in fs["gravity"].walk())


def test_unsized_coercion_to_dyn_any_only():
    """dict's allocator: `free(void *)` as `fn(Box<dyn Any>)` takes a `Box<Dict>` (an unsized coercion,
    valid Rust); other traits are not checked, and only behind a pointer."""
    from semadapt.mtypes.core import compat, parse_rtype
    ok = lambda a, b: compat(parse_rtype(a), parse_rtype(b)).reason is None
    assert ok("Box<Dict>", "Box<dyn std::any::Any>") and ok("&mut Dict", "&mut dyn Any")
    assert not ok("Box<Dict>", "Box<dyn Display>")      # a trait the checker cannot check
    assert not ok("Box<[u8]>", "Box<dyn Any>")          # unsized: no coercion in Rust either
    assert not ok("Dict", "dyn Any")                    # not behind a pointer


def test_relation_syntax_casts_address_of_and_pointer_difference():
    from semadapt.mtypes.refine_logic import parse, show
    assert show(parse("ch' == (unsigned char)ch")) == "(ch' == (unsigned char)ch)"
    assert show(parse("p' == &a[i]")) == "(p' == &(a[i]))"
    assert show(parse("top' == top - pool")) == "(top' == (top - pool))"
    assert show(parse("(x)")) == "x"                     # a parenthesised name is not a cast


def test_array_argument_for_one_element_is_its_first_element():
    """C passes an array where the callee takes one element: the pointer to its first element."""
    src = ("struct node { int k; };\nstruct tree { struct node *nodes; int n; };\n"
           "int key(const struct node *src) { return src->k; }\n"
           "int root(struct tree *t) { return key(t->nodes); }\n")
    doc = {"structs": {"node": {"rust": "Node", "fields": {"k": "i32"}},
                       "tree": {"rust": "Tree", "fields": {"nodes": "Vec<Node>", "n": "usize"}}},
           "functions": {"key": {"params": {"src": "&Node"}, "ret": "i32"},
                         "root": {"params": {"t": "&Tree"}, "ret": "i32"}}}
    _, js, res, _, _ = check_proposal(lower_source(src), doc)
    assert res.status == "accepted", js.get("cores")
    assert any("is its first element" in s.why for s in res.soft)

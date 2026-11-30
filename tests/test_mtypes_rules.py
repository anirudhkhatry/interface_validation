"""The checker's additions to the draft (docs/migration_types (1).pdf), one example per slide of the
rules deck: the checker's verdict on each, and what it rests on. The examples are copies of the rules
deck's (examples/mtypes/rules_deck/<case>, built by its run.py in the main tree) in
tests/fixtures/mtypes_conditions/<case>."""
import json
from pathlib import Path

from semadapt.mtypes.c_to_rust import check_proposal, load, lower_source

EX = Path(__file__).resolve().parent / "fixtures" / "mtypes_conditions"


def run(case: str, variant: str, want: str | None = None):
    src = load(EX / case / "src.c")
    doc = json.loads((EX / case / f"{variant}.json").read_text())
    _, _, res, pr, gen = check_proposal(lower_source(src), doc, source=src)
    if want is not None:
        assert res.status == want, (case, variant, res.status)
    return res, pr, gen


def test_lit():
    run("01_lit", "u32", "rejected")


def test_conv():
    run("02_conv", "u16", "accepted")       # the draft: u32 into u16 is a conflict


def test_as_obligation():
    res, _, _ = run("03_as", "widen", "accepted")
    assert any("u16 as usize" in n for _, n in res.conversions)


def test_byte():
    run("05_char", "u8", "accepted")       # the draft (identity): the C char -1 has no u8


def test_mut_invariance():
    run("07_mut", "i64_i32", "rejected")


def test_null():
    run("08_null", "ref", "rejected")


def test_free():
    run("09_free", "borrow", "rejected")


def test_fields():
    run("10_fields", "wrong", "rejected")


def test_len_of():
    run("11_len_of", "u32", "rejected")


def test_lifetimes():
    run("13_lifetime", "wrong_source", "rejected")


def test_icall():
    run("14_icall", "u32", "invalid")


def test_all_cores():
    res, _, _ = run("22_cores", "mixed", "rejected")
    assert len(res.cores) == 2


def test_safe():
    run("12_safe", "raw", "invalid")


def test_external():
    res, _, _ = run("20_external", "u32", "accepted")
    assert any(s.constraint.rule == "External" and not s.ok for s in res.soft)


def test_wf():
    _, pr, _ = run("23_wf", "option")
    assert any("Option is a pointer's nullability" in e for e in pr.errors)


def test_relations_are_not_checked():
    # a slot whose relation is in the relation syntax: its flows are not checked, counted as opaque
    _, _, gen = run("24_sentinel", "wrong", "accepted")
    assert any("relations off" in s.reason for _, s in gen.opaque)


def test_generics():
    res, pr, _ = run("30_generics", "generic", "accepted")
    assert any("id<T = u32>" in s.why for s in res.soft)
    assert pr.generics


def test_array_pointers():
    # `end - start` is a pointer difference, an isize
    res, _, _ = run("31_ptrdiff", "usize", "rejected")
    assert any("pointer difference" in s.why for s in res.soft)


def test_dyn_any():
    res, _, _ = run("32_dyn_any", "box", "accepted")
    assert any("unsized coercion" in n for _, n in res.conversions)


def test_float_compound():
    _, _, gen = run("33_float_compound", "u64", "rejected")
    assert not gen.opaque


def test_const_tables():
    _, _, gen = run("34_const_tables", "u8", "rejected")
    assert not gen.opaque


# the local static analyses (examples only in tests/fixtures/mtypes_conditions: 40-43)


def test_dead_stores():
    # rule Null-Live: `p = 0` is overwritten before any read, so it constrains no type
    _, _, gen = run("40_dead_stores", "ref", "accepted")
    assert not any(c.rule == "Null" for c in gen.hard)


def test_null_narrow_vars():
    # rule If-Let: q is tested against NULL, its Some value flows into deref's &i32
    run("41_null_vars", "option", "accepted")


def test_null_narrow_fields():
    # rule If-Let on fields: `if (d->id) use(d->id)`, d->id is non-NULL on that path
    res, _, _ = run("42_null_fields", "option", "accepted")
    assert any("non-NULL here (tested on this path)" in s.why for s in res.soft)


def test_overflow_checks_see_the_types_only():
    # no value ranges: `a - b` under `a >= b` and `(x >> 4) + 200` are judged by their types (soft)
    res, _, _ = run("43_ranges", "u8", "accepted")
    assert sum(not s.ok for s in res.soft) == 2

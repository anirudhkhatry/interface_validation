"""The checker's additions to the draft as conditions (semadapt/mtypes/config.py): each flag flips its
slide's example from the draft's verdict (flag off, everything else on) to the checker's (all on). The
examples are copies of the rules deck's (examples/mtypes/rules_deck/<case>, built by its run.py in the
main tree) in tests/fixtures/mtypes_conditions/<case>."""
import json
from pathlib import Path

import pytest

from semadapt.mtypes import check_proposal, load, lower_source
from semadapt.mtypes.config import CheckerConfig, current

EX = Path(__file__).resolve().parent / "fixtures" / "mtypes_conditions"


def run(case: str, variant: str, config=None):
    src = load(EX / case / "src.c")
    doc = json.loads((EX / case / f"{variant}.json").read_text())
    # the lowering reads the conditions too (generics, array_pointers, float_compound, const_tables)
    _, _, res, pr, gen = check_proposal(lower_source(src, config=config), doc, source=src, config=config)
    return res, pr, gen


def off(flag: str) -> CheckerConfig:
    return CheckerConfig().replace(**{flag: False})


def flip(flag, case, variant, draft_status, checker_status):
    res_off, _, gen_off = run(case, variant, off(flag))
    res_on, _, gen_on = run(case, variant)
    assert res_off.status == draft_status, (flag, res_off.status)
    assert res_on.status == checker_status, (flag, res_on.status)
    return res_off, gen_off, res_on, gen_on


def test_flags_in_slide_order_and_default():
    assert CheckerConfig.names()[:3] == ["lit", "conv", "as_obligation"]
    assert all(getattr(CheckerConfig(), f) for f in CheckerConfig.names())
    assert not any(getattr(CheckerConfig.draft(), f) for f in CheckerConfig.names())
    run("01_lit", "u32", CheckerConfig.draft())
    assert current() == CheckerConfig()          # the configuration is restored after a check


def test_lit():
    _, gen_off, _, _ = flip("lit", "01_lit", "u32", "accepted", "rejected")
    assert any("lit off" in s.reason for _, s in gen_off.opaque)


def test_conv():
    flip("conv", "02_conv", "u16", "rejected", "accepted")       # the draft: u32 into u16 is a conflict


def test_as_obligation():
    res_off, _, res_on, _ = flip("as_obligation", "03_as", "widen", "accepted", "accepted")
    assert not res_off.conversions
    assert any("u16 as usize" in n for _, n in res_on.conversions)


def test_byte():
    flip("byte", "05_char", "u8", "rejected", "accepted")       # identity: the C char -1 has no u8


def test_mut_invariance():
    flip("mut_invariance", "07_mut", "i64_i32", "accepted", "rejected")


def test_null():
    flip("null", "08_null", "ref", "accepted", "rejected")


def test_free():
    flip("free", "09_free", "borrow", "accepted", "rejected")


def test_fields():
    _, gen_off, _, _ = flip("fields", "10_fields", "wrong", "accepted", "rejected")
    assert sum("fields off" in s.reason for _, s in gen_off.opaque) == 2


def test_len_of():
    _, gen_off, _, _ = flip("len_of", "11_len_of", "u32", "accepted", "rejected")
    assert any("len_of off" in u.why for u in gen_off.unchecked)


def test_lifetimes():
    flip("lifetimes", "13_lifetime", "wrong_source", "accepted", "rejected")


def test_icall():
    _, gen_off, _, _ = flip("icall", "14_icall", "u32", "accepted", "invalid")
    assert any("icall off" in u.why for u in gen_off.unchecked)


def test_all_cores():
    res_off, _, res_on, _ = flip("all_cores", "22_cores", "mixed", "rejected", "rejected")
    assert (len(res_off.cores), len(res_on.cores)) == (1, 2)


def test_safe():
    flip("safe", "12_safe", "raw", "accepted", "invalid")


def test_external():
    res_off, _, res_on, _ = flip("external", "20_external", "u32", "accepted", "accepted")
    assert not any(s.constraint.rule == "External" for s in res_off.soft)
    assert any(s.constraint.rule == "External" and not s.ok for s in res_on.soft)


def test_wf():
    _, pr_off, _ = run("23_wf", "option", off("wf"))
    _, pr_on, _ = run("23_wf", "option")
    assert not pr_off.errors and any("Option is a pointer's nullability" in w for w in pr_off.warnings)
    assert any("Option is a pointer's nullability" in e for e in pr_on.errors)


def test_relations():
    res_off, gen_off, res_on, _ = flip("relations", "24_sentinel", "wrong", "accepted", "rejected")
    assert res_off.refine is None and res_on.refine.conflicts
    assert any("relations off" in s.reason for _, s in gen_off.opaque)


def test_generics():
    # off: "generics" is ignored and T is one named type, which neither caller's type fits
    _, _, res_on, _ = flip("generics", "30_generics", "generic", "rejected", "accepted")
    assert any("id<T = u32>" in s.why for s in res_on.soft)
    _, pr_off, _ = run("30_generics", "generic", off("generics"))
    assert pr_off.generics == {}


def test_array_pointers():
    # off: `end - start` is an opaque pointer operation; on: a pointer difference, an isize
    _, gen_off, res_on, _ = flip("array_pointers", "31_ptrdiff", "usize", "accepted", "rejected")
    assert any("pointer" in s.reason or "cannot see" in s.reason for _, s in gen_off.opaque)
    assert any("pointer difference" in s.why for s in res_on.soft)


def test_dyn_any():
    _, _, res_on, _ = flip("dyn_any", "32_dyn_any", "box", "rejected", "accepted")
    assert any("unsized coercion" in n for _, n in res_on.conversions)


def test_float_compound():
    _, gen_off, _, gen_on = flip("float_compound", "33_float_compound", "u64", "accepted", "rejected")
    assert gen_off.opaque and not gen_on.opaque


def test_const_tables():
    _, gen_off, _, gen_on = flip("const_tables", "34_const_tables", "u8", "accepted", "rejected")
    assert gen_off.opaque and not gen_on.opaque


def test_branch_examples_draft_verdicts():
    """The draft (every condition off) gives the branch examples the same verdict as their flag off."""
    for case, variant, want in (("30_generics", "generic", "rejected"), ("31_ptrdiff", "usize", "accepted"),
                                ("32_dyn_any", "box", "rejected"), ("33_float_compound", "u64", "accepted"),
                                ("34_const_tables", "u8", "accepted")):
        assert run(case, variant, CheckerConfig.draft())[0].status == want, case


# the local static analyses (examples only in tests/fixtures/mtypes_conditions: 40-43, and the deck's 24)


def test_dead_stores():
    # `p = 0` is overwritten before any read: on, it constrains no type; off, NULL flows into &i32
    _, gen_off, _, gen_on = flip("dead_stores", "40_dead_stores", "ref", "rejected", "accepted")
    assert any(c.rule == "Null" for c in gen_off.hard) and not any(c.rule == "Null" for c in gen_on.hard)


def test_null_narrow_vars():
    # q is tested against NULL: on, its Some value flows into deref's &i32
    flip("null_narrow_vars", "41_null_vars", "option", "rejected", "accepted")


def test_null_narrow_fields():
    # `if (d->id) use(d->id)`: on, d->id is non-NULL on that path
    _, _, res_on, _ = flip("null_narrow_fields", "42_null_fields", "option", "rejected", "accepted")
    assert any("non-NULL here (tested on this path)" in s.why for s in res_on.soft)


def test_value_ranges():
    # soft only: `a - b` under `a >= b`, `(x >> 4) + 200` in 0..215 fit u8 with the ranges, not without
    res_off, _, res_on, _ = flip("value_ranges", "43_ranges", "u8", "accepted", "accepted")
    assert sum(not s.ok for s in res_off.soft) == 2 and not any(not s.ok for s in res_on.soft)


def test_path_facts():
    # idx returns k after `if (k < 0) return -1;`: without the path fact k >= 0, Some(k) need not be a usize
    res_off, _, res_on, _ = flip("path_facts", "24_sentinel", "right", "rejected", "accepted")
    assert res_off.refine.conflicts and not res_on.refine.conflicts


def test_no_static_analysis():
    nsa = CheckerConfig.no_static_analysis()
    assert not nsa.relations and not any(getattr(nsa, f) for f in CheckerConfig.STATIC)
    assert all(getattr(nsa, f) for f in CheckerConfig.names() if f not in CheckerConfig.STATIC + ("relations",))
    for case, variant in (("40_dead_stores", "ref"), ("41_null_vars", "option"), ("42_null_fields", "option")):
        assert run(case, variant, nsa)[0].status == "rejected", case


@pytest.mark.parametrize("flag", CheckerConfig.names())
def test_every_flag_has_a_test(flag):
    assert f"test_{flag}" in globals()

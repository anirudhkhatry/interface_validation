"""Spec functions, induction lemmas, single-run summaries and the summary route (plan M2a).

The fixture `projects/bytes` is the running example of docs/main (4).pdf in (pointer, length) form."""
import copy
import json
from pathlib import Path

import pytest
import z3

from semadapt import spec, summaries
from semadapt.cfront import parse_c
from semadapt.checks import Context, run_checks
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project

ROOT = Path(__file__).resolve().parent.parent
BYTES = ROOT / "projects" / "bytes"
REF = json.loads((BYTES / "reference" / "contracts.json").read_text())


def strip_proposal():
    """The note's wrong proposal: leading zeros removed when the object is built."""
    d = copy.deepcopy(REF)
    d["functions"]["make_bytes"]["beta_ret"] = "Strip(Post(VecView(data, n)))"
    for f in ("sum_bytes", "stored_length"):
        d["functions"][f]["alpha"]["data"] = "Strip(Slice(data, len))"
    return d


def checked(d, root=BYTES):
    p = load_project(root)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(d), "test") == []
    return p, st, {(f.check, f.subject): f for f in run_checks(p, st)}


@pytest.mark.parametrize("bits,signed", [(8, False), (32, True)])
def test_every_lemma_is_proved_by_induction(bits, signed):
    for lemma in spec.lemmas(spec.family(bits, signed)).values():
        assert lemma.prove(), (lemma.name, lemma.failed)


def test_bounded_closed_forms_are_exact_within_the_bound():
    fam = spec.family(8, False)
    a, o, n = z3.Const("a", fam.A), z3.BitVec("o", 64), z3.BitVec("n", 64)
    s = z3.Solver()
    s.add(z3.ULE(n, 3), z3.Or(fam.lz_b(a, o, n, 3) != fam.lz_b(a, o, n, 6),
                              fam.sum_b(a, o, n, 3) != fam.sum_b(a, o, n, 6)))
    assert s.check() == z3.unsat


def _prove(fname, obligations=None, source=None):
    d = copy.deepcopy(REF)
    if obligations is not None:
        d["functions"][fname]["obligations"] = obligations
    p = load_project(BYTES)
    if source is not None:
        p.program = parse_c(source)
    st = init_state(p)
    apply_proposal(st, json.dumps(d), "test")
    cx = Context(p, st)
    return summaries.prove(p.program, fname, cx.contracts[fname], cx.loop_cap)


def test_summaries_find_the_notes_loop_invariants():
    r = _prove("sum_bytes")
    assert r.proved and "total = Sum(data[0:i]) as 32 bits" in r.invariant and "i <= len" in r.invariant
    r = _prove("make_bytes")
    assert r.proved and "data[0:i] = src[0:i]" in r.invariant


@pytest.mark.parametrize("fname,obligation,bug", [
    ("sum_bytes", "Return == len as u32", None),
    ("stored_length", "Return == Sum(Pre(Slice(data, len))) as usize", None),
    ("make_bytes", "Post(Slice(data, n)) == Pre(Strip(Slice(src, n)))", None),
    # bugs beyond the bound N = 3: invisible to bounded checking, caught by the invariant proof
    ("make_bytes", "Post(Slice(data, n)) == Pre(Slice(src, n))", ("data[i] = src[i];", "data[i] = src[i] + (i == 5);")),
    ("sum_bytes", "Return == Sum(Pre(Slice(data, len))) as u32",
     ("total += data[i];", "total += data[i]; if (i == 100) total++;")),
])
def test_false_summaries_are_not_proved(fname, obligation, bug):
    src = (BYTES / "bytes.c").read_text()
    if bug:
        src = src.replace(*bug)
    assert not _prove(fname, [obligation], src if bug else None).obligations


def test_reference_contracts_are_verified_for_all_sizes():
    _, st, fs = checked(REF)
    assert fs[("A", "sum_bytes")].proved and fs[("B", "sum_bytes")].proved and fs[("D", "sum_bytes")].proved
    assert st.functions["sum_bytes"].mapping_status == "certified"
    assert fs[("B", "make_bytes")].proved      # by the summary route (copy summary)


def test_strip_proposal_reproduces_the_notes_verdicts():
    _, st, fs = checked(strip_proposal())
    # Step 3: strip(d1) = strip(d2) => Sum(d1) = Sum(d2) holds for every length (summary route + lemmas)
    b_sum = fs[("B", "sum_bytes")]
    assert b_sum.ok and b_sum.proved and "from the summary" in b_sum.detail
    # Step 3: ... => |d1| = |d2| fails (a witness pair that strips to the same sequence)
    b_len = fs[("B", "stored_length")]
    assert not b_len.ok
    assert b_len.counterexample["x1"]["len"] != b_len.counterexample["x2"]["len"]
    # Step 5: the representation produced by make_bytes loses what is observed
    assert not fs[("D", "make_bytes")].ok
    assert st.functions["stored_length"].mapping_status == "falsified"


def test_hashset_input_for_find_first_is_refuted(tmp_path):
    # migcheck 2, find_first "wrong A": order is lost, so the first position is not determined
    ex = ROOT / "examples" / "find_first"
    (tmp_path / "source.c").write_text((ex / "source.c").read_text())
    spec_ = json.loads((ex / "migration.json").read_text())
    spec_["fixed_interfaces"] = {}
    (tmp_path / "migration.json").write_text(json.dumps(spec_))
    contract = {"types": "", "functions": {"find_first": {
        "target": "fn find_first(a: &HashSet<i32>, target: i32) -> Option<usize>",
        "requires": ["ValidRegion(a, n)", "ValidRegion(pos, 1)"],
        "alpha": {"a": "Set(Slice(a, n))", "target": "target"},
        "beta_ret": "If(Return != 0, Some(Post(*pos)), None)",
        "obligations": ["Return == 0 => Frame(*pos)", "Frame(Slice(a, n))"]}}}
    _, _, fs = checked(contract, tmp_path)
    b = fs[("B", "find_first")]
    assert not b.ok
    assert b.counterexample["x1"]["a"] != b.counterexample["x2"]["a"]      # different orders, same set
    assert b.counterexample["beta(x1, f(x1))"] != b.counterexample["beta(x2, f(x2))"]

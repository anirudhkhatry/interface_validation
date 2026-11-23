"""Counterexample validation on the compiled C, readable witnesses, witnesses as tests (plan M8a)."""
import json
import shutil
from pathlib import Path

import pytest

from semadapt import replay
from semadapt.checks import run_checks
from semadapt.implement import contract_problem, derive_tests
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project
from semadapt.state import MigrationState
from semadapt.transport import render_rust_module, run_rust_tests

ROOT = Path(__file__).resolve().parent.parent
gcc = pytest.mark.skipif(shutil.which("gcc") is None, reason="needs gcc")
rustc = pytest.mark.skipif(shutil.which("rustc") is None, reason="needs rustc")

FF_SET = {"target": "fn find_first(a: &HashSet<i32>, target: i32) -> Option<usize>",
          "requires": ["ValidRegion(a, n)", "ValidRegion(pos, 1)"],
          "alpha": {"a": "Set(Slice(a, n))", "target": "target"},
          "beta_ret": "If(Return != 0, Some(Post(*pos)), None)",
          "obligations": ["Return == 0 => Frame(*pos)", "Frame(Slice(a, n))"]}
FF_OK = dict(FF_SET, target="fn find_first(a: &[i32], target: i32) -> Option<usize>",
             alpha={"a": "Slice(a, n)", "target": "target"})
FF_BOOL = dict(FF_OK, target="fn find_first(a: &[i32], target: i32) -> bool", beta_ret="Return != 0")
CL_IGNORED = {"target": "fn clamp_upper(x: i32, limit: i32) -> i32", "alpha": {"x": "x", "limit": "limit"},
              "beta_ret": "Return"}


def example(tmp_path, name, source=None):
    ex = ROOT / "examples" / name
    (tmp_path / "source.c").write_text(source or (ex / "source.c").read_text())
    spec = json.loads((ex / "migration.json").read_text())
    spec["fixed_interfaces"] = {}
    (tmp_path / "migration.json").write_text(json.dumps(spec))
    return load_project(tmp_path)


def check(p, fname, contract, st=None):
    st = st or init_state(p)
    assert apply_proposal(st, json.dumps({"types": "", "functions": {fname: contract}}), "test") == []
    return st, {(f.check, f.subject): f for f in run_checks(p, st)}


@gcc
def test_b_counterexample_is_natively_confirmed_and_stored(tmp_path):
    p = example(tmp_path, "find_first")
    st, fs = check(p, "find_first", FF_SET)
    b = fs[("B", "find_first")]
    assert not b.ok and b.confirmed is True, b.replay
    assert "natively confirmed" in b.replay and "native replay" in str(b)
    cex = st.counterexamples[-1]
    assert cex.check == "B" and cex.confirmed is True
    # both C inputs of the witness are kept, as concrete C inputs
    assert [w["function"] for w in cex.witnesses] == ["find_first", "find_first"]
    assert {w["inputs"]["target"] for w in cex.witnesses} == {b.counterexample["x1"]["target"]}
    st.save(tmp_path / "s.json")
    again = MigrationState.load(tmp_path / "s.json").counterexamples[-1]
    assert again.confirmed is True and again.witnesses == cex.witnesses


@gcc
def test_d_entry_counterexample_is_natively_confirmed(tmp_path):
    st, fs = check(example(tmp_path, "find_first"), "find_first", FF_BOOL)
    d = fs[("D", "find_first")]
    assert not d.ok and d.confirmed is True, d.replay


@gcc
def test_check_c_counterexample_is_natively_confirmed():
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from test_checks import checked, proposal
    _, st, fs = checked(proposal(("age", "name"), extract_target="fn extract(r: &Record) -> AgeOnly",
                                 extra_types="struct AgeOnly { age: i32 }"))
    c = fs[("C", "extract->greet.p@run")]
    assert not c.ok and c.confirmed is True, c.replay
    # the D-cut's second run has call #1 of extract replaced by extract on other arguments: natively,
    # through a wrapper around that call site that also reports the call's arguments and result
    cut = fs[("D", "extract@run")]
    assert not cut.ok and cut.confirmed is True, cut.replay
    assert "cut!arg0" in cut.replay


@gcc
def test_undefined_behaviour_is_confirmed_by_the_sanitizers(tmp_path):
    (tmp_path / "get.c").write_text("#include <stddef.h>\nint get(const int *a, size_t n) { return a[n]; }\n")
    (tmp_path / "migration.json").write_text(json.dumps({"name": "get", "entry_points": ["get"], "N": 3}))
    p = load_project(tmp_path)
    st, fs = check(p, "get", {"target": "fn get(a: &[i32]) -> i32", "requires": ["ValidRegion(a, n)"],
                              "alpha": {"a": "Slice(a, n)"}, "beta_ret": "Return"})
    a = next(f for f in fs.values() if f.check == "A" and not f.ok)
    assert "undefined" in a.obligation
    from semadapt import transport
    if not transport._SANITIZE:
        assert a.confirmed is None
        pytest.skip("no ASan/UBSan here")
    assert a.confirmed is True and "AddressSanitizer" in a.replay, a.replay


@gcc
def test_disagreement_with_the_compiled_c_is_flagged_not_dropped(tmp_path):
    p = example(tmp_path, "clamp_upper")
    # simulate an interpreter bug: the compiled C is not the program the interpreter ran
    p.program.source = p.program.source.replace("return has_limit && x > limit ? limit : x;", "return x;")
    st, fs = check(p, "clamp_upper", CL_IGNORED)
    b = fs[("B", "clamp_upper")]
    assert not b.ok                                    # the verdict stays ...
    assert b.confirmed is False and "NOT reproduced" in b.replay   # ... flagged
    assert st.functions["clamp_upper"].mapping_status == "falsified"
    assert st.counterexamples[-1].confirmed is False and st.counterexamples[-1].witnesses == []


def test_without_gcc_nothing_is_replayed(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "gcc_available", lambda: False)
    st, fs = check(example(tmp_path, "clamp_upper"), "clamp_upper", CL_IGNORED)
    b = fs[("B", "clamp_upper")]
    assert not b.ok and b.confirmed is None and "gcc not found" in b.replay


def _ints(v):
    if isinstance(v, int):
        yield v
    elif isinstance(v, list):
        for x in v:
            yield from _ints(x)
    elif isinstance(v, dict):
        for k, x in v.items():
            if k != "__struct__":
                yield from _ints(x)


def test_witnesses_are_small_and_not_all_zero(tmp_path, monkeypatch):
    p = example(tmp_path, "clamp_upper")
    _, fs = check(p, "clamp_upper", CL_IGNORED)
    cex = fs[("B", "clamp_upper")].counterexample
    vals = [v for k in ("x1", "x2") for v in _ints(cex[k])]
    assert all(abs(v) <= replay.SMALL for v in vals) and any(vals), cex
    # the re-solve changes the witness, never the verdict
    monkeypatch.setattr(replay, "READABLE", False)
    (tmp_path / "raw").mkdir()
    _, fs2 = check(example(tmp_path / "raw", "clamp_upper"), "clamp_upper", CL_IGNORED)
    assert not fs2[("B", "clamp_upper")].ok


def test_readable_keeps_the_model_when_no_small_one_exists():
    import z3
    from semadapt.cfront import make_c_inputs, parse_c
    fn = parse_c("int f(int x) { return x; }")["f"]
    inp = make_c_inputs(fn, 3)
    x = inp.args["x"].term
    fs = [x > 1000]
    s = z3.Solver()
    s.add(*fs)
    assert s.check() == z3.sat
    m = s.model()
    m2 = replay.readable(fs, m, [inp], 3)
    assert m2.eval(x).as_long() > 1000            # constraints kept: no small model, original returned


@gcc
@rustc
def test_witnesses_of_a_rejected_proposal_become_migrated_tests(tmp_path):
    p = example(tmp_path, "find_first")
    st, fs = check(p, "find_first", FF_SET)                 # rejected: order lost (check B)
    assert not fs[("B", "find_first")].ok
    st, fs = check(p, "find_first", FF_OK, st)              # the repaired proposal passes
    assert all(f.ok for f in fs.values())
    st.functions["find_first"].frozen = True
    suite = derive_tests(p, st, "find_first")
    wit = [t for t in suite.tests if suite.sources[t.name].startswith("witness of")]
    assert len(wit) == 2, suite.sources
    prob = contract_problem(p, st, "find_first")
    module = render_rust_module(prob, wit)
    good = "fn find_first(a: &[i32], target: i32) -> Option<usize> { a.iter().position(|&x| x == target) }\n"
    # an implementation that silently re-introduces the rejected representation (a set: order lost)
    setlike = ("fn find_first(a: &[i32], target: i32) -> Option<usize> {\n"
               "    let mut s = a.to_vec(); s.sort(); s.dedup(); s.iter().position(|&x| x == target)\n}\n")
    assert all(run_rust_tests(good, module).values())
    assert not all(run_rust_tests(setlike, module).values())


@gcc
def test_edge_identity_counterexample_is_natively_confirmed():
    """Under direct composition, an edge whose representations differ is a check-A failure with a
    source value v at the edge: beta_f(v) != alpha_g(v), with v the natively computed producer result."""
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from test_checks import PEOPLE, proposal
    d = json.loads(proposal(("age", "name")))
    d["functions"]["extract"]["beta_ret"] = "Person { age: Return.name, name: Return.age }"
    p = load_project(PEOPLE)
    p.direct_composition = True
    st = init_state(p)
    assert apply_proposal(st, json.dumps(d), "test") == []
    fs = [f for f in run_checks(p, st) if not f.ok]
    assert {f.subject for f in fs} == {"extract->greet.p@run", "extract->eligible.p@run"}
    assert all(f.confirmed is True for f in fs), [f.replay for f in fs]

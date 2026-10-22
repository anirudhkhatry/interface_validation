"""docs/reason_for_global.md: local checks suffice for existence, not for modular composition."""
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_checks import PEOPLE, proposal  # noqa: E402

from semadapt.checks import run_checks  # noqa: E402
from semadapt.implement import assemble, derive_tests, run_suites  # noqa: E402
from semadapt.interface import apply_proposal, init_state  # noqa: E402
from semadapt.project import load_project  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ("A", "B")


def run(project, text):
    st = init_state(project)
    assert apply_proposal(st, text, "test") == []
    return st, run_checks(project, st)


def swapped():
    d = json.loads(proposal(("age", "name")))
    d["functions"]["extract"]["beta_ret"] = "Person { age: Return.name, name: Return.age }"
    return json.dumps(d)


@pytest.mark.skipif(shutil.which("rustc") is None, reason="needs rustc")
def test_ce1_individually_correct_functions_compose_wrongly():
    p = load_project(PEOPLE)
    st, fs = run(p, swapped())
    assert all(f.verdict == "valid" for f in fs)                    # no counterexample anywhere ...
    edge = [f for f in fs if f.check == "A" and "->" in f.subject]
    assert all("adapter required" in f.obligation for f in edge)    # ... but the edges need adapters
    impl = {"extract": "fn extract(r: &Record) -> Person { Person { age: r.name, name: r.age } }",
            "eligible": "fn eligible(p: &Person) -> bool { p.age >= 18 }",
            "greet": "fn greet(p: &Person) -> u32 { 1000u32.wrapping_add(p.name as u32) }",
            "run": "fn run(r: &Record) -> (bool, u32) { let p = extract(r); (eligible(&p), greet(&p)) }"}
    for f, code in impl.items():
        st.functions[f].implementation = code
    suites = [derive_tests(p, st, f) for f in p.topo_order()]
    res = run_suites(p, st, assemble(p, st), suites)
    passed = {s.fname: all(res[t.name][0] for t in s.tests) for s in suites}
    assert passed == {"extract": True, "eligible": True, "greet": True, "run": False}
    # requiring direct composition turns the edge requirement into counterexamples
    p.direct_composition = True
    _, fs = run(p, swapped())
    assert {f.subject for f in fs if not f.ok} == {"extract->greet.p@run", "extract->eligible.p@run"}


def test_ce2_only_the_cut_check_sees_the_lossy_intermediate():
    p = load_project(ROOT / "projects" / "people_inline")
    rec = "Record { id: r.id, age: r.age, name: r.name }"
    text = json.dumps({"types": "struct Record { id: i32, age: i32, name: i32 }\nstruct Person { age: i32 }",
                       "functions": {
                           "extract": {"target": "fn extract(r: &Record) -> Person", "alpha": {"r": rec},
                                       "beta_ret": "Person { age: Return.age }"},
                           "eligible": {"target": "fn eligible(p: &Person) -> bool",
                                        "alpha": {"p": "Person { age: p.age }"}, "beta_ret": "Return != 0"},
                           "run": {"target": "fn run(r: &Record) -> (bool, u32)", "requires": ["ValidRegion(greeting, 1)"],
                                   "alpha": {"r": rec}, "beta_ret": "(Return != 0, Post(*greeting))"}}})
    _, fs = run(p, text)
    assert {(f.check, f.subject) for f in fs if not f.ok} == {("D", "extract@run")}
    assert all(f.ok for f in fs if f.check in LOCAL or (f.check == "D" and "@" not in f.subject))


def test_ce4_cut_check_is_conservative():
    p = load_project(ROOT / "projects" / "global_context")
    text = json.dumps({"types": "struct Pair { a: i32 }", "functions": {
        "mk": {"target": "fn mk(a: i32, b: i32) -> Pair", "alpha": {"a": "a", "b": "b"}, "beta_ret": "Pair { a: Return.a }"},
        "run": {"target": "fn run(a: i32) -> (i32, u32)", "requires": ["ValidRegion(out, 1)"], "alpha": {"a": "a"},
                "beta_ret": "(Return, Post(*out))"}}})
    _, fs = run(p, text)
    bad = [f for f in fs if not f.ok]
    assert [(f.check, f.subject) for f in bad] == [("D", "mk@run")]
    # the replacement value uses b != 7, which never reaches this call site: a false alarm
    assert "'b': 7" not in str(bad[0].counterexample[[k for k in bad[0].counterexample if "v2" in k][0]])

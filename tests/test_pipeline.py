"""End-to-end interface-first migration of projects/people with a scripted (fake) LLM.

Script: the LLM first proposes an age-only Person (README-2's mistake) and two buggy
implementations (`>` instead of `>=`; `+` where C wraps). The checks must reject the
mapping before any Rust exists, record widening must repair it, and the mechanically
migrated tests must expose both implementation bugs.
"""
import re
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_checks import PEOPLE, proposal  # noqa: E402

from semadapt.implement import assemble, implementation_loop  # noqa: E402
from semadapt.interface import init_state, interface_loop  # noqa: E402
from semadapt.llm import LLMConfig, make_client  # noqa: E402
from semadapt.project import load_project  # noqa: E402
from semadapt.wraps import wrap_tests  # noqa: E402

IMPLS = {
    "extract": ["fn extract(r: &Record) -> Person { Person { age: r.age, name: r.name } }"],
    "eligible": ["fn eligible(p: &Person) -> bool { p.age > 18 }",
                 "fn eligible(p: &Person) -> bool { p.age >= 18 }"],
    "greet": ["fn greet(p: &Person) -> u32 { 1000 + p.name as u32 }",
              "fn greet(p: &Person) -> u32 { 1000u32.wrapping_add(p.name as u32) }"],
    "run": ["fn run(r: &Record) -> (bool, u32) { let p = extract(r); (eligible(&p), greet(&p)) }"],
}


@pytest.mark.skipif(shutil.which("rustc") is None, reason="needs rustc")
def test_people_migration_end_to_end(tmp_path):
    asked = []

    def llm(req):
        asked.append(req.id)
        if req.id.startswith("propose"):
            return proposal(("age",))
        _, _, fname, rnd = req.id.split("-")
        versions = IMPLS[fname]
        attempt = sum(1 for a in asked if a.startswith(f"impl-people-{fname}-"))
        return "```rust\n" + versions[min(attempt - 1, len(versions) - 1)] + "\n```"

    client = make_client(LLMConfig("fake", "fake", "", cache_dir=str(tmp_path)), fn=llm)
    project = load_project(PEOPLE)
    state = init_state(project)
    log = []
    assert interface_loop(project, state, client, tmp_path, log=log.append) == "frozen"
    assert any("[B] FAIL greet" in l for l in log) and any("[D] FAIL extract@run" in l for l in log)
    assert "name: i32" in state.types
    assert implementation_loop(project, state, client, tmp_path, log=log.append) == "passing"
    assert any("eligible: 1/" in l and "fail" in l for l in log)
    # the `+` bug fails the 2 wrap-around tests (and the witnesses of the rejected age-only proposal,
    # migrated tests since M8a, when their names are negative)
    assert any(re.search(r"greet: ([2-9])/\d+ migrated tests fail", l) for l in log)
    assert "wrapping_add" in assemble(project, state).source
    # one batch per round: round 0 asked for all four functions at once
    assert [a for a in asked if a.startswith("impl") and a.endswith("-r0")] == [
        "impl-people-extract-r0", "impl-people-eligible-r0", "impl-people-greet-r0", "impl-people-run-r0"]


def test_wrap_tests_find_defined_c_wraparound():
    from semadapt.implement import contract_problem
    project = load_project(PEOPLE)
    state = init_state(project)
    from semadapt.interface import apply_proposal
    apply_proposal(state, proposal(("age", "name")), "test")
    p = contract_problem(project, state, "greet")
    descs = {t.desc for t in wrap_tests(p)}
    assert any("negative value converted to unsigned" in d for d in descs)
    assert any("`+` wraps around" in d for d in descs)

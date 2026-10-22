"""Source-only checks A–D and the interface loop on the C version of README-2's example."""
import json
from pathlib import Path

import pytest

from semadapt.checks import run_checks
from semadapt.interface import apply_proposal, init_state, interface_loop
from semadapt.llm import LLMConfig, make_client
from semadapt.project import load_project

PEOPLE = Path(__file__).resolve().parent.parent / "projects" / "people"
RECORD = "Record { id: r.id, age: r.age, name: r.name }"


def proposal(person_fields=("age",), greet_alpha=None, greet_target="fn greet(p: &Person) -> u32",
             extract_target="fn extract(r: &Record) -> Person", extra_types=""):
    fields = ", ".join(f"{f}: i32" for f in person_fields)
    lit = lambda base: "Person { " + ", ".join(f"{f}: {base}.{f}" for f in person_fields) + " }"
    return json.dumps({
        "types": f"struct Record {{ id: i32, age: i32, name: i32 }}\nstruct Person {{ {fields} }}\n{extra_types}",
        "functions": {
            "extract": {"target": extract_target, "alpha": {"r": RECORD},
                        "beta_ret": lit("Return") if "Person" in extract_target.split("->")[1] else "AgeOnly { age: Return.age }"},
            "eligible": {"target": "fn eligible(p: &Person) -> bool", "alpha": {"p": lit("p")}, "beta_ret": "Return != 0"},
            "greet": {"target": greet_target, "alpha": {"p": greet_alpha or lit("p")}, "beta_ret": "Return"},
            "run": {"target": "fn run(r: &Record) -> (bool, u32)", "requires": ["ValidRegion(greeting, 1)"],
                    "alpha": {"r": RECORD}, "beta_ret": "(Return != 0, Post(*greeting))"}}})


def checked(text):
    p = load_project(PEOPLE)
    st = init_state(p)
    assert apply_proposal(st, text, "test") == []
    return p, st, {(f.check, f.subject): f for f in run_checks(p, st)}


def test_age_only_person_is_rejected_before_any_rust_exists():
    _, st, fs = checked(proposal(("age",)))
    assert not fs[("B", "greet")].ok              # greet cannot exist with age-only input
    assert not fs[("D", "extract@run")].ok        # extract's mapping erases what run observes
    cex = fs[("D", "extract@run")].counterexample
    assert cex["observations with v1"] != cex["observations with v2"]
    assert st.functions["greet"].mapping_status == "falsified"
    assert st.functions["extract"].mapping_status == "falsified"
    assert st.functions["eligible"].mapping_status in ("validated", "certified")


def test_full_person_passes_and_loop_free_code_is_certified():
    _, st, fs = checked(proposal(("age", "name")))
    assert all(f.ok for f in fs.values()), [str(f) for f in fs.values() if not f.ok]
    assert {f.mapping_status for f in st.functions.values()} == {"certified"}
    assert st.edges["extract->greet.p@run"].requirement == "direct"


def test_check_c_rejects_edge_without_possible_adapter():
    # extract produces a lossy `AgeOnly`; greet wants a full Person -> no adapter can exist
    text = proposal(("age", "name"), extract_target="fn extract(r: &Record) -> AgeOnly",
                    extra_types="struct AgeOnly { age: i32 }")
    _, st, fs = checked(text)
    assert fs[("A", "extract->greet.p@run")].ok      # an adapter is merely *required* ...
    assert st.edges["extract->greet.p@run"].requirement == "impossible"   # ... and C shows it cannot exist
    assert not fs[("C", "extract->greet.p@run")].ok
    # eligible's *representation* also contains `name`, so no adapter can rebuild it from
    # AgeOnly either — README-2's condition is c(beta_f(v)) = alpha_g(v), about mapped
    # representations, even though eligible's behaviour ignores the name
    assert not fs[("C", "extract->eligible.p@run")].ok


def test_check_c_accepts_edge_when_consumer_needs_less():
    # greet keeps the full Person; eligible takes an AgeOnly: AgeOnly{age} can be computed
    # from extract's Person, so an adapter exists on extract -> eligible
    d = json.loads(proposal(("age", "name"), extra_types="struct AgeOnly { age: i32 }"))
    d["functions"]["eligible"] = {"target": "fn eligible(p: &AgeOnly) -> bool",
                                  "alpha": {"p": "AgeOnly { age: p.age }"}, "beta_ret": "Return != 0"}
    p, st, fs = checked(json.dumps(d))
    assert st.edges["extract->eligible.p@run"].requirement == "adapter"
    assert fs[("C", "extract->eligible.p@run")].ok


def test_prescribed_interface_is_enforced():
    d = json.loads(proposal(("age", "name")))
    d["functions"]["run"]["target"] = "fn run(r: &Record) -> bool"
    d["functions"]["run"]["beta_ret"] = "Return != 0"
    _, _, fs = checked(json.dumps(d))
    assert not fs[("A", "run")].ok


def test_interface_loop_repairs_by_record_widening(tmp_path):
    calls = []

    def llm(req):
        calls.append(req.id)
        return proposal(("age",))          # the LLM proposes the lossy representation once
    client = make_client(LLMConfig("fake", "fake-model", "", batch=True, cache_dir=str(tmp_path)), fn=llm)
    p = load_project(PEOPLE)
    st = init_state(p)
    status = interface_loop(p, st, client, tmp_path, log=lambda *_: None)
    assert status == "frozen"
    assert calls == ["propose-people-r0"]               # repair needed no further LLM call
    assert "name: i32" in st.types
    assert "name: Return.name" in st.functions["extract"].contract.beta_ret
    assert "name: p.name" in st.functions["greet"].contract.alpha["p"]
    assert all(f.frozen for f in st.functions.values())
    assert any(c.check == "B" and c.repair_status == "repaired" for c in st.counterexamples)


def test_state_round_trips_through_json(tmp_path):
    from semadapt.state import MigrationState
    _, st, _ = checked(proposal(("age",)))
    st.save(tmp_path / "s.json")
    st2 = MigrationState.load(tmp_path / "s.json")
    assert st2.table() == st.table() and len(st2.counterexamples) == len(st.counterexamples)


def test_every_obligation_ends_as_counterexample_valid_or_timeout(monkeypatch):
    import semadapt.checks as checks
    _, _, fs = checked(proposal(("age",)))
    assert {f.verdict for f in fs.values()} == {"valid", "counterexample"}
    _, _, fs = checked(proposal(("age", "name")))
    assert {f.verdict for f in fs.values()} == {"valid"}
    monkeypatch.setattr(checks, "CHECK_TIMEOUT_S", 1e-6)   # no time at all: undecided, not "valid"
    _, st, fs = checked(proposal(("age", "name")))
    assert any(f.verdict == "timeout" for f in fs.values())
    assert all(f.verdict != "counterexample" for f in fs.values())
    assert "inconclusive" in {f.mapping_status for f in st.functions.values()}

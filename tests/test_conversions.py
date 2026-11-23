"""M4: conversions on data-flow edges (the note's Step 4, eq. (2), eq. (3), fan-in, CEGIS),
on `projects/flows` (digits, the running example's make -> sum client, impcheck's clause
terminator) and on README-2's people example."""
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_checks import PEOPLE, proposal  # noqa: E402

from semadapt import conversions, dsl  # noqa: E402
from semadapt.checks import Context, run_checks  # noqa: E402
from semadapt.interface import apply_proposal, init_state, interface_loop  # noqa: E402
from semadapt.llm import LLMConfig, make_client  # noqa: E402
from semadapt.project import load_project  # noqa: E402
from semadapt.syntax import parse_term, print_term  # noqa: E402
from semadapt.types import RSlice, RVec, R_U8  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FLOWS = ROOT / "projects" / "flows"
REF = json.loads((FLOWS / "reference" / "contracts.json").read_text())


def flows_state(changes=None, adapters=None, which="E"):
    """projects/flows with the reference contracts, some fields replaced; run checks `which`."""
    d = json.loads(json.dumps(REF))
    for f, kv in (changes or {}).items():
        d["functions"][f].update(kv)
    p = load_project(FLOWS)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(d), "test") == []
    if adapters:
        from semadapt.state import EdgeState
        for k, a in adapters.items():
            prod, rest = k.split("->")
            st.edges[k] = EdgeState(k, prod, rest.split(".")[0], rest.split(".")[1].split("@")[0], k.split("@")[1],
                                    requirement="adapter", adapter=a)
    fs = run_checks(p, st, which)
    return p, st, {f.subject: f for f in fs if f.check == "E"}


INT_SITE = "from_int->to_int.d@int_value"
STR_SITE = "from_str->to_int.d@str_value"
SUM_SITE = "make_bytes->sum_bytes.data@total"
LEN_SITE = "make_bytes->stored_length.data@count"
CLAUSE_SITE = "clause_init->clause_len.c@nlits"
LSB = {"beta_ret": "Reverse(Post(VecView(out, Return)))"}


# ------------------------------------------------------------------ syntax, types, flows


def test_conversion_terms_parse_print_and_typecheck():
    for text in ("Reverse(v)", "Strip(v)", "Push(v, 0)", "Push(Init(v), 0)", "Reverse(Strip(v))", "v.1",
                 "Person { age: v.name, name: v.age }", "v as u32"):
        t = parse_term(text)
        assert parse_term(print_term(t)) == t
    vec = RVec(R_U8)
    assert conversions.typecheck(parse_term("Reverse(v)"), vec, RSlice(R_U8), {}) == vec
    with pytest.raises(dsl.AdapterTypeError):
        conversions.typecheck(parse_term("Sum(v)"), vec, RSlice(R_U8), {})       # i128, not a sequence
    with pytest.raises(dsl.AdapterTypeError):
        conversions.typecheck(parse_term("Slice(v, 1)"), vec, RSlice(R_U8), {})  # no memory reads
    with pytest.raises(dsl.AdapterTypeError):
        conversions.typecheck(parse_term("w"), vec, RSlice(R_U8), {})            # only `v`


def test_flows_through_return_values_and_filled_buffers():
    fl = {(f.producer, f.consumer, f.caller): f.binding for f in conversions.flows(load_project(FLOWS))}
    assert fl[("from_int", "to_int", "int_value")] == {"d": ("arg", "out"), "n": ("ret",)}
    assert fl[("make_bytes", "sum_bytes", "total")] == {"data": ("arg", "data"), "len": ("arg", "n")}
    assert fl[("clause_init", "clause_len", "nlits")]["m"] == ("op", "+", ("ret",), ("const", 1))


# ------------------------------------------------------------------ eq. (2): verify; construction


def test_reference_flows_compose_directly_and_are_proved():
    _, st, fs = flows_state()
    for k in (INT_SITE, STR_SITE, SUM_SITE, LEN_SITE, CLAUSE_SITE):
        assert fs[k].ok and fs[k].proved, str(fs[k])
        assert st.edges[k].requirement == "direct"


def test_digit_order_mismatch_gets_reverse_constructed():
    # the consumer reads digits least significant first (bigint `mixed_digit_order`)
    _, st, fs = flows_state({"to_int": {"alpha": {"d": "Reverse(Slice(d, n))"}}})
    for k in (INT_SITE, STR_SITE):
        assert fs[k].ok and st.edges[k].adapter == "Reverse(v)", str(fs[k])
        assert st.edges[k].status == "verified" and fs[k].proved      # Reverse is exact for every length


def test_repaired_proposal_strip_on_the_edge_is_verified_and_identity_refuted():
    # the note: make keeps the full sequence, sum's alpha strips: the conversion on make -> sum
    # is Strip, on make -> length the identity
    rep = {"sum_bytes": {"alpha": {"data": "Strip(Slice(data, len))"}}}
    _, st, fs = flows_state(rep)
    assert st.edges[SUM_SITE].adapter == "Strip(v)" and st.edges[SUM_SITE].status == "verified"
    assert fs[SUM_SITE].proved
    assert st.edges[LEN_SITE].requirement == "direct"
    # a wrong given conversion is refuted with a real producer value (leading zero), and replaced
    _, st, fs = flows_state(rep, adapters={SUM_SITE: "v"})
    f = fs[SUM_SITE]
    assert not f.ok and f.affected == []                 # a conversion failure, not a contract failure
    cex = f.counterexample
    assert cex["c(beta_f(v))"] != cex["alpha_g(v)"] and cex["c(beta_f(v))"][0] == 0
    assert st.edges[SUM_SITE].adapter == "Strip(v)"
    assert st.functions["sum_bytes"].mapping_status in ("validated", "certified")


def test_clause_terminator_push_zero_verified_overwrite_last_refuted():
    drop = {"clause_init": {"beta_ret": "Post(VecView(out, Return))"}}     # the producer drops the 0
    _, st, fs = flows_state(drop)
    assert st.edges[CLAUSE_SITE].adapter == "Push(v, 0)" and fs[CLAUSE_SITE].proved
    _, st, fs = flows_state(drop, adapters={CLAUSE_SITE: "Push(Init(v), 0)"})
    f = fs[CLAUSE_SITE]
    assert not f.ok
    cex = f.counterexample
    b = cex["beta_f(v)"]                       # a nonempty clause: overwrite_last drops its last literal
    assert b and cex["c(beta_f(v))"] == b[:-1] + [0] and cex["alpha_g(v)"] == b + [0]
    assert st.edges[CLAUSE_SITE].adapter == "Push(v, 0)"


def test_no_conversion_exists_when_the_producer_merges_values():
    # from_str strips leading zeros, to_int keeps C's digits: "01" and "1" are the same Rust value
    # but... to_int's alpha (the full sequence) distinguishes them: eq. (3) fails
    _, st, fs = flows_state({"from_str": {"beta_ret": "Strip(Post(VecView(out, Return)))"}})
    f = fs[STR_SITE]
    assert not f.ok and set(f.affected) == {"from_str", "to_int"}
    assert st.edges[STR_SITE].requirement == "impossible"


# ------------------------------------------------------------------ fan-in


def test_fan_in_from_str_msb_from_int_lsb():
    _, st, fs = flows_state({"from_int": LSB})
    assert st.edges[INT_SITE].adapter == "Reverse(v)"          # each flow alone is fixable ...
    assert st.edges[STR_SITE].requirement == "direct"
    fan = [f for k, f in fs.items() if k.startswith("fan-in to_int.d")]
    assert len(fan) == 1 and not fan[0].ok and fan[0].affected == []   # ... one shared conversion is not
    cex = fan[0].counterexample
    assert cex["alpha_to_int(v1)"] == list(reversed(cex["alpha_to_int(v2)"])) != cex["alpha_to_int(v2)"]
    _, _, fs = flows_state()
    assert all(f.ok for k, f in fs.items() if k.startswith("fan-in"))


# ------------------------------------------------------------------ people: struct re-packing


def test_swapped_fields_get_a_repacking_conversion():
    p = load_project(PEOPLE)
    st = init_state(p)
    d = json.loads(proposal(("age", "name")))
    d["functions"]["extract"]["beta_ret"] = "Person { age: Return.name, name: Return.age }"
    assert apply_proposal(st, json.dumps(d), "test") == []
    fs = run_checks(p, st)
    assert all(f.ok for f in fs), [str(f) for f in fs if not f.ok]
    for k in ("extract->greet.p@run", "extract->eligible.p@run"):
        assert st.edges[k].adapter == "Person { age: v.name, name: v.age }"
        assert st.edges[k].status == "verified"


# ------------------------------------------------------------------ LLM (CEGIS)


def _arith_case():
    """The producer drops the clause terminator; candidates are disabled by the tests."""
    return {"clause_init": {"beta_ret": "Post(VecView(out, Return))"}}


def test_llm_constructs_conversion_after_counterexample(tmp_path, monkeypatch):
    # disable the deterministic candidates, so the LLM must construct the conversion
    monkeypatch.setattr(conversions, "candidates", lambda *a: iter(()))
    p, st, fs = flows_state(_arith_case())
    assert st.edges[CLAUSE_SITE].status == "missing"
    seen = []

    def llm(req):
        seen.append(req)
        return json.dumps({"conversion": "Push(Init(v), 0)" if len(seen) == 1 else "Push(v, 0)"})
    client = make_client(LLMConfig("fake", "fake-model", "", batch=True, cache_dir=str(tmp_path)), fn=llm)
    assert conversions.resolve(p, st, client, tmp_path, log=lambda *_: None) == "done"
    assert [r.id for r in seen] == ["convert-flows-clause_init_clause_len_c_nlits-r0",
                                    "convert-flows-clause_init_clause_len_c_nlits-r1"]
    assert "Push(Init(v), 0)` was refuted" in seen[1].prompt        # the counterexample goes back
    assert st.edges[CLAUSE_SITE].adapter == "Push(v, 0)" and st.edges[CLAUSE_SITE].status == "verified"


def test_llm_conversion_offline_waits_and_resumes(tmp_path, monkeypatch):
    monkeypatch.setattr(conversions, "candidates", lambda *a: iter(()))
    p, st, _ = flows_state(_arith_case())
    cache = tmp_path / "llm"
    client = make_client(LLMConfig("recorded", "m", "", cache_dir=str(cache)))
    assert conversions.resolve(p, st, client, cache, log=lambda *_: None) == "waiting"
    rid = "convert-flows-clause_init_clause_len_c_nlits-r0"
    assert (cache / "prompts" / f"{rid}.txt").exists()
    (cache / "manual").mkdir(parents=True, exist_ok=True)
    (cache / "manual" / f"{rid}.txt").write_text('{"conversion": "Push(v, 0)"}')
    assert conversions.resolve(p, st, client, cache, log=lambda *_: None) == "done"
    assert st.edges[CLAUSE_SITE].adapter == "Push(v, 0)"


def test_interface_loop_freezes_with_constructed_conversion(tmp_path):
    d = json.loads(json.dumps(REF))
    d["functions"]["clause_init"]["beta_ret"] = "Post(VecView(out, Return))"
    calls = []

    def llm(req):
        calls.append(req.id)
        return json.dumps(d)
    client = make_client(LLMConfig("fake", "fake-model", "", batch=True, cache_dir=str(tmp_path)), fn=llm)
    p = load_project(FLOWS)
    st = init_state(p)
    assert interface_loop(p, st, client, tmp_path, log=lambda *_: None) == "frozen"
    assert calls == ["propose-flows-r0"]                    # construction needed no LLM
    assert st.edges[CLAUSE_SITE].adapter == "Push(v, 0)"


# ------------------------------------------------------------------ insertion


def test_rust_rendering_of_conversions():
    r = conversions.rust_expr
    assert r(parse_term("v")) == "v.clone()"
    assert r(parse_term("Person { age: v.name, name: v.age }")) == "Person { age: v.name.clone(), name: v.age.clone() }"
    assert "reverse()" in r(parse_term("Reverse(v)"))
    with pytest.raises(ValueError):
        r(parse_term("v + 1"))


@pytest.mark.skipif(shutil.which("rustc") is None, reason="needs rustc")
def test_inserted_helpers_compile_and_agree_with_the_term_semantics(tmp_path):
    """Differential: each helper, compiled by rustc, maps sample values as the DSL term says."""
    import subprocess
    from semadapt.implement import assemble
    import z3
    from semadapt.values import SeqV, concretize, u64
    p, st, _ = flows_state({"to_int": {"alpha": {"d": "Reverse(Slice(d, n))"}},
                            "sum_bytes": {"alpha": {"data": "Strip(Slice(data, len))"}},
                            "clause_init": {"beta_ret": "Post(VecView(out, Return))"}})
    helpers = conversions.rust_helpers(p, st)
    names = {h["key"]: h["name"] for h in helpers}
    assert {INT_SITE, STR_SITE, SUM_SITE, CLAUSE_SITE} <= set(names)
    crate = assemble(p, st).source
    assert all(h["source"] in crate for h in helpers)
    tests = []
    for key, sample in ((INT_SITE, [1, 2, 3]), (SUM_SITE, [0, 0, 7]), (CLAUSE_SITE, [5, -6])):
        term = parse_term(st.edges[key].adapter)
        bits, signed = (32, True) if key == CLAUSE_SITE else (8, False)
        arr = z3.K(z3.BitVecSort(64), z3.BitVecVal(0, bits))
        for i, x in enumerate(sample):
            arr = z3.Store(arr, u64(i), z3.BitVecVal(x, bits))
        solver = z3.Solver()
        solver.check()
        want = concretize(conversions.apply(term, SeqV(arr, u64(0), u64(len(sample)), bits, signed, "vec"), 8),
                          solver.model())
        want = want["vec"] if isinstance(want, dict) else want
        tests.append(f"assert_eq!({names[key]}(&vec!{sample}), vec!{want});")
    src = crate + "\nfn main() {\n    " + "\n    ".join(tests) + "\n}\n"
    (tmp_path / "m.rs").write_text(src)
    c = subprocess.run(["rustc", "--edition", "2021", "-A", "dead_code", "-o", str(tmp_path / "m"),
                        str(tmp_path / "m.rs")], capture_output=True, text=True)
    assert c.returncode == 0, c.stderr
    assert subprocess.run([str(tmp_path / "m")]).returncode == 0


def test_impl_request_tells_the_caller_to_apply_the_conversion():
    from semadapt.implement import impl_request
    p, st, _ = flows_state({"sum_bytes": {"alpha": {"data": "Strip(Slice(data, len))"}}})
    prompt = impl_request(p, st, "total", 0).prompt
    assert conversions.helper_name(SUM_SITE) in prompt and "Strip(v)" in prompt
    assert conversions.helper_name(SUM_SITE) not in impl_request(p, st, "count", 0).prompt


@pytest.mark.skipif(shutil.which("rustc") is None, reason="needs rustc")
def test_inserted_conversions_repair_the_composition_of_ce1():
    """docs/reason_for_global.md CE1: extract swaps age/name, every function passes its own
    tests and `run` fails. With the constructed conversions applied at the call sites (as
    impl_request instructs), the migrated tests of `run` pass."""
    from semadapt.implement import assemble, derive_tests, run_suites
    p = load_project(PEOPLE)
    st = init_state(p)
    d = json.loads(proposal(("age", "name")))
    d["functions"]["extract"]["beta_ret"] = "Person { age: Return.name, name: Return.age }"
    assert apply_proposal(st, json.dumps(d), "test") == []
    run_checks(p, st)
    names = {h["consumer"]: h["name"] for h in conversions.rust_helpers(p, st)}
    impl = {"extract": "fn extract(r: &Record) -> Person { Person { age: r.name, name: r.age } }",
            "eligible": "fn eligible(p: &Person) -> bool { p.age >= 18 }",
            "greet": "fn greet(p: &Person) -> u32 { 1000u32.wrapping_add(p.name as u32) }",
            "run": "fn run(r: &Record) -> (bool, u32) { let p = extract(r); "
                   f"(eligible(&{names['eligible']}(&p)), greet(&{names['greet']}(&p))) }}"}
    for f, code in impl.items():
        st.functions[f].implementation = code
    suites = [derive_tests(p, st, f) for f in p.topo_order()]
    res = run_suites(p, st, assemble(p, st), suites)
    assert all(res[t.name][0] for s in suites for t in s.tests)

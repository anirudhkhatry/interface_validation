"""CBMC back end, W1-core (docs/milestones/CBMC_core.md): checks A and B on harnesses built from the
contracts, run by CBMC on the real C. Skipped when `cbmc` is not installed."""
import json
import shutil
from pathlib import Path

import pytest

from semadapt.checks import run_checks
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project

pytestmark = pytest.mark.skipif(shutil.which("cbmc") is None, reason="cbmc is not installed")

ROOT = Path(__file__).resolve().parent.parent
BIGINT = ROOT / "projects" / "bigint_cbmc"
PEOPLE = ROOT / "projects" / "people"


def checked(root, text, which="AB", backend="cbmc"):
    p = load_project(root)
    p.backend = backend
    st = init_state(p)
    assert apply_proposal(st, text, "test") == []
    fs = run_checks(p, st, which)
    by = {}
    for f in fs:
        by.setdefault((f.check, f.subject), []).append(f)
    return st, fs, by


def failed(by, check, subject):
    return [f for f in by.get((check, subject), []) if not f.ok]


def project(tmp_path, c_source: str, contracts: dict, **spec):
    (tmp_path / "f.c").write_text(c_source)
    (tmp_path / "migration.json").write_text(json.dumps({"name": "t", "sources": ["f.c"], "backend": "cbmc",
                                                         "N": spec.pop("N", 3), **spec}))
    return tmp_path, json.dumps(contracts)


# ---------------------------------------------------------------- the CRUST-bench bigint edge


EDGE = "bigint_from_digits->bigint_to_int.n@parse_int"


def test_bigint_digit_order_mismatch_is_refuted_with_a_string_witness():
    st, fs, by = checked(BIGINT, (BIGINT / "reference" / "contracts.json").read_text())
    [f] = failed(by, "A", EDGE)
    cex = f.counterexample
    s = cex["x"]["s (as text)"]
    assert s.isdigit() and s != s[::-1]                    # a non-palindromic decimal string
    msb = cex["beta_bigint_from_digits(v)"]["digits"]
    lsb = cex["alpha_bigint_to_int(v)"]["digits"]
    assert msb == [int(c) for c in s] and lsb == msb[::-1]
    assert st.functions["bigint_from_digits"].mapping_status == "falsified"
    # the functions themselves are fine: A (UB, reads, obligations) and B pass
    for name in ("bigint_from_digits", "bigint_to_int"):
        assert not failed(by, "A", name) and not failed(by, "B", name)


def test_bigint_with_reverse_passes():
    st, fs, by = checked(BIGINT, (BIGINT / "reference" / "contracts_lsb.json").read_text(), "ABC")
    assert all(f.ok for f in fs), [str(f) for f in fs if not f.ok]
    [edge] = by[("A", EDGE)]
    assert edge.ok and not edge.unsupported and "identity" in edge.obligation
    assert st.edges[EDGE].requirement == "direct"
    assert [f.verdict for f in by[("C", EDGE)]] == ["valid"]
    # bounded (string inputs of at most N bytes), never certified
    assert {st.functions[n].mapping_status for n in ("bigint_from_digits", "bigint_to_int")} == {"validated"}


def test_backend_selected_in_migration_json():
    p = load_project(BIGINT)
    assert p.backend == "cbmc" and p.functions == ["bigint_to_int", "bigint_from_digits"] or \
        set(p.functions) == {"bigint_to_int", "bigint_from_digits"}
    assert [e.key() for e in p.edges] == [EDGE]


# ---------------------------------------------------------------- parity with the z3 back end


RECORD = "Record { id: r.id, age: r.age, name: r.name }"


def people(person_fields):
    lit = lambda base: "Person { " + ", ".join(f"{f}: {base}.{f}" for f in person_fields) + " }"
    fields = ", ".join(f"{f}: i32" for f in person_fields)
    return json.dumps({
        "types": f"struct Record {{ id: i32, age: i32, name: i32 }}\nstruct Person {{ {fields} }}",
        "functions": {
            "extract": {"target": "fn extract(r: &Record) -> Person", "alpha": {"r": RECORD}, "beta_ret": lit("Return")},
            "eligible": {"target": "fn eligible(p: &Person) -> bool", "alpha": {"p": lit("p")}, "beta_ret": "Return != 0"},
            "greet": {"target": "fn greet(p: &Person) -> u32", "alpha": {"p": lit("p")}, "beta_ret": "Return"},
            "run": {"target": "fn run(r: &Record) -> (bool, u32)", "requires": ["ValidRegion(greeting, 1)"],
                    "alpha": {"r": RECORD}, "beta_ret": "(Return != 0, Post(*greeting))"}}})


def test_people_age_only_greet_fails_b_like_z3():
    _, _, by = checked(PEOPLE, people(("age",)), "AB")
    [f] = failed(by, "B", "greet")
    x1, x2 = f.counterexample["x1"]["p"], f.counterexample["x2"]["p"]
    assert x1["age"] == x2["age"] and x1["name"] != x2["name"]
    assert f.counterexample["beta(x1, f(x1))"] != f.counterexample["beta(x2, f(x2))"]
    assert not failed(by, "B", "eligible")


def test_people_full_person_is_certified():
    st, fs, _ = checked(PEOPLE, people(("age", "name")), "AB")
    assert all(f.ok for f in fs), [str(f) for f in fs if not f.ok]
    # loop-free, struct inputs without pointers, `greeting` a single location: exhaustive
    assert {f.mapping_status for f in st.functions.values()} == {"certified"}


# ---------------------------------------------------------------- check A on small programs


SUM_C = """
int sum(const int *a, int n) {
    int s = 0;
    for (int i = 0; i < n; i++) s += a[i];
    return s;
}
void clear(unsigned char *a, unsigned long n, unsigned long k) {
    for (unsigned long i = 0; i < n; i++) a[i] = 0;
    if (k < n) a[k] = 1;
}
"""


def test_undefined_behaviour_and_obligations(tmp_path):
    root, text = project(tmp_path, SUM_C, {"functions": {
        "sum": {"target": "fn sum(a: &[i32]) -> i32", "requires": ["ValidRegion(a, n)"],
                "alpha": {"a": "Slice(a, n)"}, "beta_ret": "Return"},
        "clear": {"target": "fn clear(a: &mut [u8], k: usize)", "requires": ["ValidRegion(a, n)"],
                  "alpha": {"a": "SliceMut(a, n)", "k": "k"}, "beta_ret": "()",
                  "beta_post": {"a": "Post(SliceMut(a, n))"},
                  "obligations": ["FrameOutside(a, n)", "k >= n => Post(Slice(a, n)) == Pre(Slice(a, n))"]}}})
    _, _, by = checked(root, text, "A")
    [ub] = failed(by, "A", "sum")
    assert "undefined" in ub.detail and "overflow" in ub.detail      # signed overflow of s += a[i]
    assert len(ub.counterexample["x"]["a"]) >= 2
    [ob] = failed(by, "A", "clear")
    assert "Pre(Slice(a, n))" in ob.obligation                     # the snapshot read: a[0:n] was zeroed
    assert any(v != 0 for v in ob.counterexample["x"]["a"])


def test_reads_outside_requires_are_refuted(tmp_path):
    root, text = project(tmp_path, SUM_C, {"functions": {
        "sum": {"target": "fn sum(a: &[i32]) -> i32", "requires": ["ValidRegion(a, n)", "n <= 1"],
                "alpha": {"a": "Slice(a, n + 1)"}, "beta_ret": "Return"},
        "clear": {"target": "fn clear(a: &mut [u8], k: usize)", "requires": ["ValidRegion(a, n)"],
                  "alpha": {"a": "SliceMut(a, n)", "k": "k"}, "beta_ret": "()",
                  "beta_post": {"a": "Post(SliceMut(a, k))"}}}})
    _, _, by = checked(root, text, "A")
    [a] = failed(by, "A", "sum")
    assert a.obligation == "alpha reads only memory that D makes valid"
    [b] = failed(by, "A", "clear")
    assert b.obligation == "beta reads only memory that D makes valid"
    assert b.counterexample["x"]["k"] > len(b.counterexample["x"]["a"])


def test_vacuous_requires_is_inconclusive_and_gaps_never_refute(tmp_path):
    root, text = project(tmp_path, SUM_C + "int apply(int (*f)(int), int x) { return f(x); }\n", {"functions": {
        "sum": {"target": "fn sum(a: &[i32]) -> i32", "requires": ["ValidRegion(a, n)", "n > 5"],
                "alpha": {"a": "Slice(a, n)"}, "beta_ret": "Return"}}}, functions=["sum", "apply"])
    st, fs, by = checked(root, text, "AB")
    assert any(f.vacuous_bound for f in by[("A", "sum")])          # no input of > 5 elements within N = 3
    assert st.functions["sum"].mapping_status == "inconclusive"
    assert failed(by, "A", "apply")                               # no contract: as on the z3 back end
    assert all(f.ok for f in fs if f.subject == "sum")


def test_translation_gap_is_inconclusive(tmp_path):
    root, text = project(tmp_path, "int apply(int (*f)(int, void *), void *c, int x) { return f(x, c); }\n",
                         {"functions": {"apply": {"target": "fn apply(f: impl FnMut(i32) -> i32, x: i32) -> i32",
                                                  "alpha": {"f": "Closure(f, c)", "x": "x"}, "beta_ret": "Return"}}})
    st, fs, by = checked(root, text, "AB")
    assert all(f.ok for f in fs)
    assert any(f.unsupported for f in by[("B", "apply")])
    assert st.functions["apply"].mapping_status == "inconclusive"


def test_checks_c_d_e_run_on_cbmc():
    """W2-checks implemented C, D and E on CBMC (tests/test_cbmc_cde.py): none is a placeholder."""
    text = (PEOPLE / "reference" / "contracts.json").read_text()
    _, fs, by = checked(PEOPLE, text, "CDE")
    assert {f.check for f in fs} == {"C", "D", "E"}
    assert all(f.ok and not f.unsupported and "not implemented" not in f.detail for f in fs), \
        [str(f) for f in fs if not f.ok or f.unsupported]


def test_translation_of_spec_terms_agrees_with_semantics(tmp_path):
    """Sum, Strip, Count, Reverse, Push, Init, Set, Sorted, Option/Result, tuples and If, against the
    z3 back end's verdicts: each obligation below holds (both back ends pass), and its negation fails
    on CBMC."""
    src = "int id(const unsigned char *a, unsigned long n, int x) { return x; }\n"
    holds = [
        "Sum(Pre(Slice(a, n))) == Sum(Pre(Strip(Slice(a, n))))",
        "Count(Pre(Slice(a, n)), 0) + Count(Pre(Slice(a, n)), 1) <= n",
        "Pre(Reverse(Reverse(Slice(a, n)))) == Pre(Slice(a, n))",
        "Pre(Init(Push(Slice(a, n), 7))) == Pre(Slice(a, n))",
        "Set(Pre(Slice(a, n))) == Set(Pre(Reverse(Slice(a, n))))",
        "Sorted(Pre(Slice(a, n))) == Sorted(Pre(Reverse(Slice(a, n))))",
        "If(n > 0, Some(Return), None) == OptionIf(n > 0, x)",
        "(Return, n) == (x, n)",
        "ResultIf(x > 0, x, n) != ResultIf(x <= 0, x, n)",
    ]
    wrong = [
        "Pre(Reverse(Slice(a, n))) == Pre(Slice(a, n))",
        "Pre(Slice(a, n)) == Sorted(Pre(Slice(a, n)))",
        "Sum(Pre(Slice(a, n))) == Sum(Pre(Init(Slice(a, n))))",
    ]
    for obls, ok in ((holds, True), (wrong, False)):
        for o in obls:
            root, text = project(tmp_path, src, {"functions": {"id": {
                "target": "fn id(a: &[u8], x: i32) -> i32", "requires": ["ValidRegion(a, n)"],
                "alpha": {"a": "Slice(a, n)", "x": "x"}, "beta_ret": "Return", "obligations": [o]}}})
            _, fs, by = checked(root, text, "A")
            assert all(not f.unsupported for f in fs), (o, [str(f) for f in fs])
            assert (not failed(by, "A", "id")) == ok, (o, [str(f) for f in failed(by, "A", "id")])
            if ok:
                _, zfs, zby = checked(root, text, "A", backend="z3")
                assert not failed(zby, "A", "id"), (o, [str(f) for f in failed(zby, "A", "id")])


# ---------------------------------------------------------------- the real bigint_from_string (W1-dsl's CStr)


BIGINT_CSTR = ROOT / "projects" / "bigint_cstr"


def test_real_bigint_from_string_with_cstr():
    """The unchanged `bigint_from_string(const char *)` with `alpha.s = CStr(n)` (needs W1-dsl's CStr:
    skipped before that branch is merged)."""
    from semadapt import dsl
    if not hasattr(dsl, "CStr"):
        pytest.skip("CStr(p) comes with W1-dsl")
    edge = "bigint_from_string->bigint_to_int.n@parse_int"
    _, _, by = checked(BIGINT_CSTR, (BIGINT_CSTR / "reference" / "contracts.json").read_text())
    [f] = failed(by, "A", edge)
    s = f.counterexample["x"]["n (as text)"]
    assert s.isdigit() and s != s[::-1]
    assert f.counterexample["alpha_bigint_to_int(v)"]["digits"] == [int(c) for c in reversed(s)]
    st, fs, by = checked(BIGINT_CSTR, (BIGINT_CSTR / "reference" / "contracts_lsb.json").read_text())
    assert all(f.ok for f in fs), [str(f) for f in fs if not f.ok]
    assert st.functions["bigint_from_string"].mapping_status == "validated"

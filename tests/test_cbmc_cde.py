"""CBMC back end, W2-checks (docs/milestones/CBMC_cde.md): checks C, D (entry and cut) and E on
harnesses run by CBMC on the real C. Each case refutes / passes where the z3 back end has a known
verdict, and the two back ends agree. Skipped when `cbmc` is not installed."""
import copy
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_adequacy import BOOL, BYTES, FIND_FIRST, OBS, OPTION, POS0, REF as BYTES_REF, strip_proposal  # noqa: E402
from test_checks import PEOPLE, proposal  # noqa: E402
from test_conversions import CLAUSE_SITE, FLOWS, INT_SITE, LSB, REF as FLOWS_REF, STR_SITE, SUM_SITE  # noqa: E402

from semadapt.checks import run_checks  # noqa: E402
from semadapt.interface import apply_proposal, init_state  # noqa: E402
from semadapt.project import load_project  # noqa: E402
from semadapt.state import EdgeState  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("cbmc") is None, reason="cbmc is not installed")


def both(root, text, which, adapters=None, **settings):
    """{backend: (state, {(check, subject): [findings]})} for the z3 and the CBMC back end."""
    out = {}
    for be in ("z3", "cbmc"):
        p = load_project(root)
        for k, v in settings.items():
            setattr(p, k, v)
        p.backend = be
        st = init_state(p)
        assert apply_proposal(st, text, "test") == []
        for k, a in (adapters or {}).items():
            prod, rest = k.split("->")
            st.edges[k] = EdgeState(k, prod, rest.split(".")[0], rest.split(".")[1].split("@")[0], k.split("@")[1],
                                    requirement="adapter", adapter=a)
        by = {}
        for f in run_checks(p, st, which):
            by.setdefault((f.check, f.subject), []).append(f)
        out[be] = (st, by)
    return out


def agree(res, checks="CDE"):
    """Same subjects, and the same verdict on each (pass / refutation; inconclusive never on CBMC here)."""
    (_, z), (_, c) = res["z3"], res["cbmc"]
    zs = {k: [f.ok for f in v] for k, v in z.items() if k[0] in checks}
    cs = {k: [f.ok for f in v] for k, v in c.items() if k[0] in checks}
    assert zs == cs, (zs, cs)
    for v in c.values():
        for f in v:
            if f.check in checks:
                assert not f.unsupported and not f.timed_out, str(f)


def one(res, be, check, subject):
    [f] = res[be][1][(check, subject)]
    return f


# ---------------------------------------------------------------- C (people: lossy AgeOnly)


def test_c_refutes_a_lossy_producer_and_accepts_a_smaller_consumer():
    text = proposal(("age", "name"), extract_target="fn extract(r: &Record) -> AgeOnly",
                    extra_types="struct AgeOnly { age: i32 }")
    res = both(PEOPLE, text, "AC")
    agree(res, "C")
    st, _ = res["cbmc"]
    for k in ("extract->greet.p@run", "extract->eligible.p@run"):
        f = one(res, "cbmc", "C", k)
        assert not f.ok and set(f.affected) == {"extract", "greet" if "greet" in k else "eligible"}
        cex = f.counterexample
        assert cex["beta_extract(v1) = beta_extract(v2)"]["age"] == cex["v1"]["r"]["age"] == cex["v2"]["r"]["age"]
        assert cex["alpha_" + k.split("->")[1].split(".")[0] + "(v1)"] != \
            cex["alpha_" + k.split("->")[1].split(".")[0] + "(v2)"]
        assert st.edges[k].requirement == "impossible"
    d = json.loads(proposal(("age", "name"), extra_types="struct AgeOnly { age: i32 }"))
    d["functions"]["eligible"] = {"target": "fn eligible(p: &AgeOnly) -> bool",
                                  "alpha": {"p": "AgeOnly { age: p.age }"}, "beta_ret": "Return != 0"}
    res = both(PEOPLE, json.dumps(d), "AC")
    agree(res, "C")
    f = one(res, "cbmc", "C", "extract->eligible.p@run")
    assert f.ok and f.exhaustive          # loop-free, scalar inputs: certified as on z3
    assert res["cbmc"][0].edges["extract->eligible.p@run"].status == "validated"


# ---------------------------------------------------------------- D-cut (people: record widening)


def test_d_cut_refutes_age_only_person_and_passes_the_full_one():
    res = both(PEOPLE, proposal(("age",)), "D")
    agree(res, "D")
    f = one(res, "cbmc", "D", "extract@run")
    assert not f.ok and f.affected == ["extract"]
    cex = f.counterexample
    assert cex["observations with v1"] != cex["observations with v2"]
    assert cex["run inputs"]["r"]["age"] == cex["another transition of extract (its inputs)"]["r"]["age"]
    assert one(res, "cbmc", "D", "greet@run").ok and one(res, "cbmc", "D", "eligible@run").ok
    res = both(PEOPLE, proposal(("age", "name")), "D")
    agree(res, "D")
    assert all(f.exhaustive for v in res["cbmc"][1].values() for f in v)


# ---------------------------------------------------------------- D-cut with effects (bytes_struct client)


def test_client_cut_with_memory_effects_strip_refuted_identity_passes():
    res = both(BYTES, json.dumps(strip_proposal()), "D")
    agree(res, "D")
    f = one(res, "cbmc", "D", "make_bytes@client")
    assert not f.ok and "drops an effect" in f.detail
    o1, o2 = f.counterexample["observations with v1"], f.counterexample["observations with v2"]
    assert o1[0]["sum"] == o2[0]["sum"] and o1[0]["len"] != o2[0]["len"]      # strip lost leading zeros
    res = both(BYTES, json.dumps(BYTES_REF), "D")
    agree(res, "D")
    assert one(res, "cbmc", "D", "make_bytes@client").ok


# ---------------------------------------------------------------- D-entry, saved state (find_first)


def test_d_entry_saved_state_on_find_first():
    ff = dict(fixed_interfaces={}, observations=OBS)
    res = both(FIND_FIRST, json.dumps(OPTION), "D", saved={"find_first": {}}, **ff)
    agree(res, "D")
    f = one(res, "cbmc", "D", "find_first")
    assert not f.ok and "no saved state" in f.detail
    cex = f.counterexample
    assert cex["beta (equal)"] == "None"                                   # not found in either run ...
    assert cex["observations x1"][1] != cex["observations x2"][1]         # ... *pos left at the caller's value
    res = both(FIND_FIRST, json.dumps(OPTION), "D", saved=POS0, **ff)
    agree(res, "D")
    f = one(res, "cbmc", "D", "find_first")
    assert f.ok and "pos0 = Pre(*pos)" in f.detail
    res = both(FIND_FIRST, json.dumps(BOOL), "D", saved=POS0, **ff)
    agree(res, "D")
    f = one(res, "cbmc", "D", "find_first")
    assert not f.ok and f.counterexample["beta (equal)"] == 1
    assert f.counterexample["observations x1"][1] != f.counterexample["observations x2"][1]


# ---------------------------------------------------------------- E (flows: digit order, fan-in, eq. 3)


def flows(changes=None, adapters=None, which="E"):
    d = copy.deepcopy(FLOWS_REF)
    for f, kv in (changes or {}).items():
        d["functions"][f].update(kv)
    return both(FLOWS, json.dumps(d), which, adapters)


def test_e_digit_order_reverse_constructed_and_fan_in_refuted():
    res = flows({"to_int": {"alpha": {"d": "Reverse(Slice(d, n))"}}})
    agree(res, "E")
    st, _ = res["cbmc"]
    for k in (INT_SITE, STR_SITE):
        assert one(res, "cbmc", "E", k).ok and st.edges[k].adapter == "Reverse(v)"
        assert st.edges[k].status == "validated"          # bounded on CBMC (z3: proved for every length)
    res = flows({"from_int": LSB})
    agree(res, "E")
    st, by = res["cbmc"]
    assert st.edges[INT_SITE].adapter == "Reverse(v)" and st.edges[STR_SITE].requirement == "direct"
    [fan] = [f for k, v in by.items() if k[1].startswith("fan-in to_int.d") for f in v]
    assert not fan.ok and fan.affected == []                # never a contract failure
    cex = fan.counterexample
    assert cex["alpha_to_int(v1)"] == list(reversed(cex["alpha_to_int(v2)"])) != cex["alpha_to_int(v2)"]


def test_e_given_conversion_refuted_and_replaced_and_eq3_refuted():
    rep = {"sum_bytes": {"alpha": {"data": "Strip(Slice(data, len))"}}}
    res = flows(rep, adapters={SUM_SITE: "v"})
    agree(res, "E")
    st, _ = res["cbmc"]
    f = one(res, "cbmc", "E", SUM_SITE)
    assert not f.ok and f.affected == []
    cex = f.counterexample
    assert cex["c(beta_f(v))"] != cex["alpha_g(v)"] and cex["c(beta_f(v))"][0] == 0
    assert st.edges[SUM_SITE].adapter == "Strip(v)"
    res = flows({"clause_init": {"beta_ret": "Post(VecView(out, Return))"}}, adapters={CLAUSE_SITE: "Push(Init(v), 0)"})
    agree(res, "E")
    f = one(res, "cbmc", "E", CLAUSE_SITE)
    b = f.counterexample["beta_f(v)"]
    assert not f.ok and b and f.counterexample["c(beta_f(v))"] == b[:-1] + [0]
    assert f.counterexample["alpha_g(v)"] == b + [0]
    assert res["cbmc"][0].edges[CLAUSE_SITE].adapter == "Push(v, 0)"
    # eq. (3) on a buffer flow: from_str strips leading zeros, to_int's alpha keeps them
    res = flows({"from_str": {"beta_ret": "Strip(Post(VecView(out, Return)))"}}, which="CE")
    agree(res, "CE")
    f = one(res, "cbmc", "E", STR_SITE)
    assert not f.ok and set(f.affected) == {"from_str", "to_int"}
    assert res["cbmc"][0].edges[STR_SITE].requirement == "impossible"


# ---------------------------------------------------------------- D-cut: the call site, not the call order


SITES = """
int f(int x) { return x; }
int pick(int a, int b) { return b; }
int ep(int a, int b) { return pick(f(a), f(b)); }
"""


def _sites_project(tmp_path):
    (tmp_path / "s.c").write_text(SITES)
    (tmp_path / "migration.json").write_text(json.dumps({
        "name": "sites", "sources": ["s.c"], "entry_points": ["ep"], "observations": {"ep": ["ret"]}, "N": 2}))
    return tmp_path, json.dumps({"types": "", "functions": {
        "f": {"target": "fn f(x: i32) -> i32", "alpha": {"x": "x"}, "beta_ret": "0"},   # erases everything
        "ep": {"target": "fn ep(a: i32, b: i32) -> i32", "alpha": {"a": "a", "b": "b"}, "beta_ret": "Return"}}})


def test_d_cut_is_tied_to_the_call_site(tmp_path):
    root, text = _sites_project(tmp_path)
    res = both(root, text, "D")
    fs = {f.obligation.split(" in ")[0]: f for f in res["cbmc"][1][("D", "f@ep")]}
    # site #1 is f(a), whose value pick ignores; site #2 is f(b), which ep returns
    assert fs["beta_f at call #1"].ok and fs["beta_f at call #1"].exhaustive
    assert not fs["beta_f at call #2"].ok
    zs = {f.obligation.split(" in ")[0]: f.ok for f in res["z3"][1][("D", "f@ep")]}
    assert zs == {k: f.ok for k, f in fs.items()}


def test_d_cut_translation_gap_is_inconclusive(tmp_path):
    (tmp_path / "g.c").write_text("""
struct node { int v; int *next; };
int get(struct node *n) { return n->v; }
int ep(struct node *n) { return get(n); }
""")
    (tmp_path / "migration.json").write_text(json.dumps({
        "name": "gap", "sources": ["g.c"], "entry_points": ["ep"], "observations": {"ep": ["ret"]}, "N": 2,
        "backend": "cbmc"}))
    text = json.dumps({"types": "", "functions": {
        "get": {"target": "fn get(n: &i32) -> i32", "requires": ["ValidRegion(n, 1)"], "alpha": {"n": "n.v"},
                "beta_ret": "Return"},
        "ep": {"target": "fn ep(n: &i32) -> i32", "requires": ["ValidRegion(n, 1)"], "alpha": {"n": "n.v"},
               "beta_ret": "Return"}}})
    p = load_project(tmp_path)
    st = init_state(p)
    assert apply_proposal(st, text, "test") == []
    [cut] = [f for f in run_checks(p, st, "D") if f.subject == "get@ep"]
    assert cut.ok and cut.unsupported and "pointers inside the pointee" in cut.detail

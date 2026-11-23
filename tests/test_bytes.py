"""The note's running example, verbatim (plan M5): `Bytes { uint8_t *data; size_t len; }` with a
malloc'd buffer, `make_bytes`, `sum_bytes`, `stored_length`, and a client that calls `make_bytes`
and then both consumers on the same object (`projects/bytes_struct`).

Steps 3-5 of docs/main (4).pdf, for the wrong `strip` proposal and for the identity `Vec<u8>`."""
import copy
import json
from pathlib import Path

import pytest
import z3

from semadapt import checks
from semadapt.checks import Context, Side, _edge_query, assumption_report, run_checks
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project
from semadapt.values import val_eq

ROOT = Path(__file__).resolve().parent.parent
BYTES = ROOT / "projects" / "bytes_struct"
REF = json.loads((BYTES / "reference" / "contracts.json").read_text())


def strip_proposal():
    """beta_make(d) = strip(d), alpha_sum(d) = strip(d), alpha_length(d) = strip(d)."""
    d = copy.deepcopy(REF)
    d["functions"]["make_bytes"]["beta_ret"] = "Strip(Post(VecView(Return.data, Return.len)))"
    for f in ("sum_bytes", "stored_length"):
        d["functions"][f]["alpha"]["b"] = "Strip(VecView(b.data, b.len))"
    return d


def checked(d):
    p = load_project(BYTES)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(d), "test") == []
    return p, st, {(f.check, f.subject): f for f in run_checks(p, st)}


@pytest.fixture(scope="module")
def strip_run():
    return checked(strip_proposal())


@pytest.fixture(scope="module")
def ref_run():
    return checked(REF)


def _strip(xs):
    while xs and xs[0] == 0:
        xs = xs[1:]
    return xs


def test_flows_come_from_the_client():
    p = load_project(BYTES)
    assert p.functions == ["make_bytes", "sum_bytes", "stored_length"]      # the client is not migrated
    assert {(e.producer, e.consumer, e.param, e.caller) for e in p.edges} == {
        ("make_bytes", "sum_bytes", "b", "client"), ("make_bytes", "stored_length", "b", "client")}


def test_step3_strip_is_refuted_for_stored_length_only(strip_run):
    _, st, fs = strip_run
    b_sum = fs[("B", "sum_bytes")]
    assert b_sum.ok          # strip(d1) = strip(d2) => Sum(d1) = Sum(d2)
    b_len = fs[("B", "stored_length")]
    assert not b_len.ok      # strip(d1) = strip(d2) => |d1| = |d2| fails
    x1, x2 = b_len.counterexample["x1"]["b"], b_len.counterexample["x2"]["b"]
    d1, d2 = x1["data"][:x1["len"]], x2["data"][:x2["len"]]
    assert _strip(d1) == _strip(d2) and len(d1) != len(d2)
    assert st.functions["stored_length"].mapping_status == "falsified"


def test_step3_the_notes_witness_7_vs_0_7(strip_run):
    """[7] and [0, 7]: alpha_length merges them, stored_length tells them apart."""
    p, st, _ = strip_run
    cx = Context(p, st)
    m = cx.contracts["stored_length"]
    sides = [Side(cx, "stored_length", t) for t in ("w1.", "w2.")]
    pins = []
    for s, d in zip(sides, ([7], [0, 7])):
        b = s.inputs.args["b"]
        pins += [b.fields["len"].term == len(d), z3.Not(b.fields["data"].null)]
        pins += [z3.Select(s.inputs.mem["b.data"], i) == x for i, x in enumerate(d)]
        pins.append(s.domain(m))
    a1, a2 = (s.alpha(m, cx.sigs["stored_length"])[0] for s in sides)
    solver = z3.Solver()
    solver.add(*pins)
    assert solver.check() == z3.sat
    solver.add(z3.Not(val_eq(a1, a2, cx.N)))
    assert solver.check() == z3.unsat         # same Rust input for both


def test_step4_edges_pass_under_strip_everywhere(strip_run):
    """Constraint 2 with identity conversions (A5), and eq. (3): the proposal is consistent
    across the flows, it just cannot support the length computation."""
    p, st, fs = strip_run
    for g in ("sum_bytes", "stored_length"):
        key = f"make_bytes->{g}.b@client"
        assert fs[("A", key)].ok and "identity adapter" in fs[("A", key)].obligation
        assert fs[("C", key)].ok
        cx = Context(p, st)
        edge = next(e for e in p.edges if e.key() == key)
        assert _edge_query(cx, edge, identity=False)[0] is None  # eq. (3) directly


def test_step5_constraint3_at_the_client_refutes_strip(strip_run):
    _, st, fs = strip_run
    cut = fs[("D", "make_bytes@client")]
    assert not cut.ok
    cex = cut.counterexample
    o1, o2 = cex["observations with make_bytes's actual effect"], cex["observations with another effect of make_bytes"]
    assert o1["sum"] == o2["sum"] and o1["len"] != o2["len"]    # Obs = (Sum, |.|) differ in the length only
    assert st.functions["make_bytes"].mapping_status == "falsified"
    # the consumers' own cuts at the client pass
    assert fs[("D", "sum_bytes@client")].ok and fs[("D", "stored_length@client")].ok


def test_identity_representation_passes_everything(ref_run):
    _, st, fs = ref_run
    assert all(f.ok for f in fs.values()), [str(f) for f in fs.values() if not f.ok]
    # unbounded where the summary machinery allows: the copy loop into the malloc'd block,
    # the sum loop over b.data, check B of all three, D at the entry points
    for key in [("A", "make_bytes"), ("A", "sum_bytes"), ("A", "stored_length"), ("B", "make_bytes"),
                ("B", "sum_bytes"), ("B", "stored_length"), ("D", "sum_bytes"), ("D", "stored_length")]:
        assert fs[key].proved, key
    assert "heap#1[0:i] = src[0:i]" in fs[("A", "make_bytes")].detail
    assert "total = Sum(b.data[0:i]) as 32 bits" in fs[("A", "sum_bytes")].detail
    # the client cuts are proved by backward propagation through the summaries (plan M6)
    for g in ("make_bytes", "sum_bytes", "stored_length"):
        assert fs[("D", f"{g}@client")].ok and fs[("D", f"{g}@client")].proved
    # still validated: the edge checks at the client (A5 identity, C, and M4's conversion check E,
    # which never changes a status) are bounded: the producer returns a struct with a heap pointer
    assert {(f.check, f.subject) for f in fs.values() if not f.exhaustive} == {
        (c, f"make_bytes->{g}.b@client") for c in "ACE" for g in ("sum_bytes", "stored_length")}
    assert {f.mapping_status for f in st.functions.values()} == {"validated"}


def test_allocation_success_is_a_reported_assumption(ref_run):
    p, st, _ = ref_run
    rows = {r["clause"]: r["status"] for r in assumption_report(p, st, "make_bytes")}
    assert rows["allocation succeeds: malloc / calloc never return NULL"] == "model"
    assert rows["allocation succeeds"] == "stated"
    assert not any("allocation" in a for a in checks.model_assumptions(p, "stored_length"))

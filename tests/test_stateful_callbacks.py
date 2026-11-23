"""Stateful callbacks (plan M5; migcheck 2, example 3 `apply`): with "callbacks": "stateful" a call
f(x, ctx) returns G(x, c) and moves the context's state c to H(x, c), G and H uninterpreted.
The proposal matrix of guy_impl/migcheck 2/results.txt, example 3 (`projects/apply_ctx`):

    proposal                                  C1 (check B)   C2/C3 (check D at apply and at the client)
    FnMut closure owning ctx, returns ctx'     pass           pass
    wrong A: Fn closure, ctx' not returned     pass           refuted
    wrong B: ctx frozen at entry               refuted        refuted
"""
import copy
import json
from pathlib import Path

import pytest

from semadapt import checks
from semadapt.checks import run_checks
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project

ROOT = Path(__file__).resolve().parent.parent
APPLY = ROOT / "projects" / "apply_ctx"
REF = json.loads((APPLY / "reference" / "contracts.json").read_text())


def wrong_a():
    """Fn closure: the context's effects are not returned to the caller."""
    d = copy.deepcopy(REF)
    f = d["functions"]["apply"]
    f["target"] = "fn apply(a: &mut [i32], f: impl FnMut(i32) -> i32)"
    del f["beta_post"]["f"]
    return d


def wrong_b():
    """The context frozen at entry: x -> f(x, ctx0) for every element."""
    d = wrong_a()
    d["functions"]["apply"]["alpha"]["f"] = "FrozenClosure(f, ctx)"
    return d


def checked(d, root=APPLY):
    p = load_project(root)
    st = init_state(p)
    assert apply_proposal(st, json.dumps(d), "test") == []
    return p, st, {(f.check, f.subject): f for f in run_checks(p, st)}


def test_fnmut_closure_returning_the_state_passes():
    _, st, fs = checked(REF)
    assert all(f.ok for f in fs.values()), [str(f) for f in fs.values() if not f.ok]
    assert ("D", "apply@client") in fs
    assert st.functions["apply"].mapping_status == "validated"


def test_fn_closure_dropping_ctx_effects_is_refuted_by_c2_c3():
    _, st, fs = checked(wrong_a())
    assert fs[("B", "apply")].ok                         # C1 holds
    d = fs[("D", "apply")]                               # C3: the final ctx state is observed
    assert not d.ok
    obs1, obs2 = d.counterexample["observations x1"], d.counterexample["observations x2"]
    assert obs1[0] == obs2[0] and obs1[1] != obs2[1]     # same a', different ctx'
    assert not fs[("D", "apply@client")].ok              # C2: the second call needs ctx'
    assert st.functions["apply"].mapping_status == "falsified"


def test_ctx_frozen_at_entry_is_refuted_by_c1():
    _, _, fs = checked(wrong_b())
    b = fs[("B", "apply")]
    assert not b.ok
    x1, x2 = b.counterexample["x1"], b.counterexample["x2"]
    assert x1["a"] == x2["a"] and x1["ctx"]["state"] != x2["ctx"]["state"]
    assert b.counterexample["beta(x1, f(x1))"] != b.counterexample["beta(x2, f(x2))"]


def test_the_domain_assumption_is_reported():
    p, _, _ = checked(REF)
    text = " ".join(checks.model_assumptions(p, "apply"))
    assert "callbacks write only their context" in text and "pure" not in text


def test_pure_callbacks_stay_the_default(tmp_path):
    """Without "callbacks": "stateful" the context is an opaque token and the callback a pure
    function: the Fn proposal (no ctx in beta) passes, as before."""
    for f in ("apply.c", "migration.json"):
        (tmp_path / f).write_text((APPLY / f).read_text())
    spec = json.loads((APPLY / "migration.json").read_text())
    del spec["callbacks"]
    spec["observations"] = {"apply": ["a"]}
    spec["clients"]["client"]["observations"] = ["a"]
    (tmp_path / "migration.json").write_text(json.dumps(spec))
    p, _, fs = checked(wrong_a(), tmp_path)
    assert all(f.ok for f in fs.values()), [str(f) for f in fs.values() if not f.ok]
    assert "pure functions" in " ".join(checks.model_assumptions(p, "apply"))


def test_unknown_callback_mode_is_rejected(tmp_path):
    for f in ("apply.c", "migration.json"):
        (tmp_path / f).write_text((APPLY / f).read_text())
    spec = json.loads((APPLY / "migration.json").read_text())
    spec["callbacks"] = "magic"
    (tmp_path / "migration.json").write_text(json.dumps(spec))
    with pytest.raises(ValueError):
        load_project(tmp_path)

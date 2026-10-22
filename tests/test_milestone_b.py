"""Milestone B: static role inference and skeleton generation."""
import pytest

from semadapt import dsl
from semadapt.examples import EXAMPLES, hand_adapter, load_problem
from semadapt.roles import infer_c_roles, infer_rust_roles
from semadapt.space import CandidateSpace


def roles_of(name):
    p = load_problem(name)
    return p, infer_c_roles(p)


def test_find_first_roles():
    _, r = roles_of("find_first")
    assert ("a", dsl.Var("n")) in [(b[0], b[1]) for b in r.bounds]
    (out, succ, _), = r.out_params
    assert out == "pos" and succ == dsl.Cmp("!=", dsl.Return(), dsl.lit(0))
    assert r.status_values == {0, 1}


def test_append_roles():
    _, r = roles_of("append")
    assert [(l[0], l[1]) for l in r.logical_len] == [("a", "len")]
    assert [(c[0], c[2]) for c in r.capacity] == [("a", "cap")]
    assert "buffer" in r.params["a"] and "in-out" in r.params["len"]


def test_apply_closure_candidate():
    _, r = roles_of("apply")
    assert [(f, c) for f, c, _ in r.closures] == [("f", "ctx")]


def test_clamp_flag_payload():
    _, r = roles_of("clamp_upper")
    assert [(f, p, pol) for f, p, pol, _ in r.flag_payload] == [("has_limit", "limit", "!=0")]


def test_rust_roles():
    p = load_problem("append")
    assert infer_rust_roles(p.rsig) == {"a": "mutable-vec", "value": "scalar", "<return>": "unit"}


@pytest.mark.parametrize("name", EXAMPLES)
def test_best_skeleton_is_intended_adapter(name):
    p, r = roles_of(name)
    space = CandidateSpace(p, r)
    best = space.best()
    hand = hand_adapter(name)
    assert best.alpha == hand.alpha
    assert best.gamma_ret == hand.gamma_ret
    assert best.gamma_post == hand.gamma_post
    assert set(map(dsl.pretty, best.obligations)) == set(map(dsl.pretty, hand.obligations))
    assert space.covered(best) == []
    dsl.typecheck_adapter(best, p.csig, p.rsig)
    # every component of the intended adapter is backed by static evidence
    assert all("no static evidence" not in " ".join(ev) for ev in best.evidence.values())


def test_skeletons_have_holes():
    p, r = roles_of("find_first")
    space = CandidateSpace(p, r)
    templates = [dsl.pretty(s.template) for s in space.skeletons["alpha.a"]]
    assert "Slice(a, ?len)" in templates
    assert "If(?ok, Some(?v), None)" in [dsl.pretty(s.template) for s in space.skeletons["gamma.ret"]]

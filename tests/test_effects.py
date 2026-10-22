"""A caller passes its pointer parameter to a callee that writes through it.

    void bump(struct counter *c) { c->n = c->n + 1; }
    int  use_c(struct counter *c) { bump(c); return 0; }
    unsigned run(struct counter *c) { use_c(c); return c->n; }

If use_c's Rust interface takes `&Counter` while bump needs `&mut Counter`, use_c must pass
a copy and bump's write is lost; run observes it. Check A records that a copy is required
(argument edges); check D (cut over the callee's memory effect) rejects the interface when
the lost write is observable, and only then.
"""
import json

import pytest

from semadapt.checks import run_checks
from semadapt.interface import apply_proposal, init_state
from semadapt.project import load_project

C_SRC = """struct counter { unsigned n; };
void bump(struct counter *c) { c->n = c->n + 1; }
int use_c(struct counter *c) { bump(c); return 0; }
unsigned peek(struct counter *c) { return c->n; }
unsigned run(struct counter *c) { use_c(c); return c->n; }
unsigned run_peek(struct counter *c) { peek(c); return c->n; }
"""
TYPES = "#[derive(Debug, Clone, Copy, PartialEq, Eq)]\nstruct Counter { n: u32 }"


def _fn(target, beta_ret="Return", mut=False):
    c = {"target": target, "requires": ["ValidRegion(c, 1)"], "alpha": {"c": "Counter { n: (*c).n }"},
         "beta_ret": beta_ret, "beta_post": {}, "obligations": []}
    if mut:
        c["beta_post"] = {"c": "Post(Counter { n: (*c).n })"}
    return c


def _check(tmp_path, entry, observations, use_c_mut, direct=False):
    (tmp_path / "counter.c").write_text(C_SRC)
    (tmp_path / "migration.json").write_text(json.dumps({
        "name": "counter", "entry_points": [entry], "observations": {entry: observations},
        "direct_composition": direct, "N": 2}))
    project = load_project(tmp_path)
    state = init_state(project)
    funcs = {
        "bump": _fn("fn bump(c: &mut Counter)", "()", mut=True),
        "use_c": _fn(f"fn use_c(c: &{'mut ' if use_c_mut else ''}Counter) -> i32", mut=use_c_mut),
        "peek": _fn("fn peek(c: &Counter) -> u32"),
        "run": _fn("fn run(c: &Counter) -> u32"),
        "run_peek": _fn("fn run_peek(c: &Counter) -> u32"),
    }
    assert not apply_proposal(state, json.dumps({"types": TYPES, "functions": funcs}), "test")
    return project, {(f.check, f.subject): f for f in run_checks(project, state)}


def test_argument_edges_are_found(tmp_path):
    project, _ = _check(tmp_path, "run", ["ret"], use_c_mut=False)
    assert {e.key() for e in project.arg_edges} == {
        "use_c.c->bump.c", "run.c->use_c.c", "run_peek.c->peek.c"}


def test_immutable_caller_of_mutating_callee_needs_a_copy(tmp_path):
    _, f = _check(tmp_path, "run", ["ret"], use_c_mut=False)
    a = f[("A", "use_c.c->bump.c")]
    assert a.ok and "requires a copy" in a.detail


def test_copy_is_a_failure_under_direct_composition(tmp_path):
    _, f = _check(tmp_path, "run", ["ret"], use_c_mut=False, direct=True)
    assert not f[("A", "use_c.c->bump.c")].ok


def test_lost_write_observed_by_the_caller_is_rejected(tmp_path):
    # use_c: &Counter drops bump's write; run returns the written value
    _, f = _check(tmp_path, "run", ["ret"], use_c_mut=False)
    d = f[("D", "use_c@run")]
    assert not d.ok and d.affected == ["use_c"]


def test_lost_write_at_an_observed_entry_point_is_rejected(tmp_path):
    _, f = _check(tmp_path, "use_c", ["ret", "c"], use_c_mut=False)
    assert not f[("D", "use_c")].ok


def test_mutable_interface_keeps_the_write(tmp_path):
    _, f = _check(tmp_path, "run", ["ret"], use_c_mut=True)
    assert f[("D", "use_c@run")].ok
    assert f[("A", "use_c.c->bump.c")].ok and "requires a copy" not in f[("A", "use_c.c->bump.c")].detail


def test_read_only_callee_is_not_flagged(tmp_path):
    # peek only reads through its pointer: cutting its effect must not change run_peek's observations
    _, f = _check(tmp_path, "run_peek", ["ret"], use_c_mut=False)
    assert f[("D", "peek@run_peek")].ok

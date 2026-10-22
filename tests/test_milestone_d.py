"""Milestone D: counterfactual source tests, transport to executable Rust tests, native C oracles."""
from functools import lru_cache

import pytest

from semadapt.counterfactual import derive_delta, generate_tests, mutations
from semadapt.examples import EXAMPLES, EXAMPLES_DIR, hand_adapter, load_problem
from semadapt.transport import (interpreter_oracle, oracle_agrees, render_rust_module,
                                run_rust_tests, transport_tests)


@lru_cache(maxsize=None)
def generated(name):
    p = load_problem(name)
    m = hand_adapter(name)
    st = generate_tests(p, m)
    rt = transport_tests(p, m, st)
    return p, m, st, rt, render_rust_module(p, rt)


def _test_for(name, needle):
    p, _, st, _, _ = generated(name)
    t = next(t for t in st if needle in t.mutation)
    return p, t


def test_boundary_test_for_slice_length_mutation():
    p, t = _test_for("find_first", "Slice(a, n) -> length - 1")
    assert t.method == "relational" and "n |-> n - 1" in t.mutation
    a, n, target = t.inputs["a"], t.inputs["n"], t.inputs["target"]
    # the target occurs at the boundary element a[n-1] and nowhere before it
    assert n >= 1 and a[n - 1] == target and target not in a[:n - 1]


def test_success_and_failure_tests_for_out_param_option():
    p, succ = _test_for("find_first", "-> always None")
    _, fail = _test_for("find_first", "-> always Some")
    assert interpreter_oracle(p, succ.model)["ret"] == 1
    assert interpreter_oracle(p, fail.model)["ret"] == 0


def test_delta_derivation():
    p = load_problem("clamp_upper")
    m = hand_adapter("clamp_upper")
    flip = next(x for x in mutations(p, m) if "negated guard" in x.desc)
    assert flip.delta is not None and "has_limit |->" in flip.delta.desc
    p = load_problem("append")
    m = hand_adapter("append")
    mem = next(x for x in mutations(p, m) if x.component == "alpha.a" and "length - 1" in x.desc)
    assert derive_delta(m, mem.mutant).desc == "*len |-> *len - 1"


@pytest.mark.parametrize("name", EXAMPLES)
def test_transported_tests_pass_on_correct_rust(name):
    p, _, st, rt, module = generated(name)
    assert rt and len(rt) == len(st)
    results = run_rust_tests(p.rprog.source, module)
    assert len(results) == len(rt) and all(results.values()), results


@pytest.mark.parametrize("name,bug", [(n, b.name) for n in EXAMPLES
                                      for b in sorted((EXAMPLES_DIR / n / "bugs").glob("*.rs"))])
def test_transported_tests_kill_seeded_bug(name, bug):
    _, _, _, rt, module = generated(name)
    results = run_rust_tests((EXAMPLES_DIR / name / "bugs" / bug).read_text(), module)
    assert len(results) == len(rt)
    assert not all(results.values()), f"no transported test fails on {bug}"


@pytest.mark.parametrize("name", EXAMPLES)
def test_native_c_oracle_agrees_with_interpreter(name):
    p, _, st, _, _ = generated(name)
    for t in st:
        assert oracle_agrees(p, t.model), t

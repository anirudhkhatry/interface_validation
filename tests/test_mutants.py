"""Step 7: mutation-guided source tests, migrated mechanically through the contract."""
import shutil

import pytest

from semadapt import dsl
from semadapt.benchmarks import ALL, base_dir, bugs, ground_truth, load_benchmark
from semadapt.counterfactual import generate_tests
from semadapt.mutants import (OPERATORS, MutationReport, generate_mutation_tests, kill_test, migrate,
                              mutate)
from semadapt.transport import render_rust_module, run_rust_tests, transport_tests

needs_rustc = pytest.mark.skipif(shutil.which("rustc") is None, reason="rustc not installed")


@pytest.fixture(scope="module")
def results():
    """Per pair: mutation report, migrated tests, and kill results on target + seeded bugs."""
    out = {}
    for name in ALL:
        p = load_benchmark(name)
        gt = ground_truth(name)
        rep = MutationReport()
        tests = generate_mutation_tests(p, observe=gt, report=rep)
        rtests = migrate(p, gt, tests)
        row = {"report": rep, "migrated": rtests, "bugs": {}, "cf_bugs": {}}
        if shutil.which("rustc"):
            d = base_dir(name) / name
            module = render_rust_module(p, rtests)
            cf_module = render_rust_module(p, transport_tests(p, gt, generate_tests(p, gt)))
            row["target"] = run_rust_tests((d / "target.rs").read_text(), module)
            for b in bugs(name):
                src = (d / b).read_text()
                row["bugs"][b] = any(not ok for ok in run_rust_tests(src, module).values())
                row["cf_bugs"][b] = any(not ok for ok in run_rust_tests(src, cf_module).values())
        out[name] = row
    return out


def test_every_function_has_mutants():
    for name in ALL:
        p = load_benchmark(name)
        assert mutate(p.cprog, name), name


def test_mutation_scores(results):
    print("\nmutation scores (killable = distinguishable through the contract, N = 3)")
    killed = total = 0
    for name, r in results.items():
        rep = r["report"]
        assert not rep.unsupported, (name, rep.unsupported)
        k, n = len(rep.killed), len(rep.killed) + len(rep.survived)
        killed, total = killed + k, total + n
        surv = ", ".join(m.desc for m in rep.survived)
        print(f"  {name:12s} {k:3d}/{n:3d} = {rep.score:.2f}" + (f"   survived: {surv}" if surv else ""))
    print(f"  {'TOTAL':12s} {killed:3d}/{total:3d} = {killed / total:.2f}")
    # measured: 156/166 = 0.94; every survivor inspected is equivalent under the contract
    # (e.g. `return 1 -> return 2` when the contract only observes Return != 0)
    assert killed / total >= 0.9


@needs_rustc
def test_migrated_tests_pass_on_correct_targets(results):
    for name, r in results.items():
        assert len(r["migrated"]) == len(r["report"].killed), name
        assert r["target"] and all(r["target"].values()), (name, r["target"])


@needs_rustc
def test_migrated_tests_kill_seeded_bugs(results):
    print("\nseeded bugs killed:   mutation-derived | counterfactual (adapter-mutation)")
    km = kc = n = 0
    for name, r in results.items():
        for b, killed in r["bugs"].items():
            cf = r["cf_bugs"][b]
            km, kc, n = km + killed, kc + cf, n + 1
            print(f"  {name:12s} {b:26s} {'killed' if killed else 'MISSED':8s} | {'killed' if cf else 'MISSED'}")
    print(f"  total: mutation-derived {km}/{n}, counterfactual {kc}/{n}")
    # measured: 17/17 (with unmerged kill-test exploration, see test below)
    assert km >= n - 1


def test_contract_observation_makes_unobservable_mutants_equivalent():
    p = load_benchmark("find_first")
    gt = ground_truth("find_first")
    m = next(m for m in mutate(p.cprog, "find_first") if m.desc == "constant 1 -> 2")
    assert kill_test(p, m) is not None                 # the raw return value differs (1 vs 2) ...
    assert kill_test(p, m, observe=gt) is None         # ... but the contract only observes Return != 0


def test_boundary_mutant_yields_boundary_input():
    p = load_benchmark("find_first")
    m = next(m for m in mutate(p.cprog, "find_first", ["boundary"]))
    t = kill_test(p, m, observe=ground_truth("find_first"))
    # i <= n reads a[n]: the original is defined, the mutant reads out of bounds or differs
    assert t is not None
    assert t.expected["ret"] in (0, 1)


def test_operators_cover_the_catalogue():
    p = load_benchmark("clamp_upper")
    ops = {m.operator for m in mutate(p.cprog, "clamp_upper")}
    assert {"relational", "logical", "negate", "return"} <= ops
    assert set(OPERATORS) >= ops


def test_merged_exploration_finds_output_difference():
    p = load_benchmark("get_or")
    gt = ground_truth("get_or")
    m = next(m for m in mutate(p.cprog, "get_or", ["relational"]) if m.desc == "`!=` -> `==`")
    t = kill_test(p, m, observe=gt, merge=True)
    assert t is not None and t.reason == "output"

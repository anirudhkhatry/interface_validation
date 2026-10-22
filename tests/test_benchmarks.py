"""Milestone E benchmark data: ground truths verify, seeded bugs are exposed, sources compile."""
import shutil
import subprocess

import pytest

from semadapt.benchmarks import ALL, BENCHMARKS, META, base_dir, bugs, ground_truth, load_benchmark
from semadapt.dsl import typecheck_adapter

BUG_CASES = [(n, b) for n in ALL for b in bugs(n)]


def test_metadata_covers_every_bug():
    for n in ALL:
        assert set(META[n]["bugs"]) == set(bugs(n)), n
        assert META[n]["idioms"]


@pytest.mark.parametrize("name", ALL)
def test_ground_truth_verifies(name):
    p = load_benchmark(name)
    m = ground_truth(name)
    typecheck_adapter(m, p.csig, p.rsig)
    r = p.check(m)
    assert r.ok, str(r.cex)
    assert r.warnings == []


@pytest.mark.parametrize("name,bug", BUG_CASES)
def test_seeded_bug_exposed_by_ground_truth(name, bug):
    r = load_benchmark(name, rust=bug).check(ground_truth(name))
    assert not r.ok
    assert r.cex.kind in ("mismatch", "rust-panic")


def _sources(kind):
    out = []
    for n in ALL:
        d = base_dir(n) / n
        if kind == "c":
            out.append(d / "source.c")
        else:
            out.append(d / "target.rs")
            out += [d / b for b in bugs(n)]
    return out


@pytest.mark.skipif(shutil.which("gcc") is None, reason="gcc not available")
@pytest.mark.parametrize("path", _sources("c"), ids=lambda p: f"{p.parent.name}/{p.name}")
def test_c_source_compiles(path, tmp_path):
    subprocess.run(["gcc", "-std=c11", "-Wall", "-c", str(path), "-o", str(tmp_path / "o.o")],
                   check=True, capture_output=True)


@pytest.mark.skipif(shutil.which("rustc") is None, reason="rustc not available")
@pytest.mark.parametrize("path", _sources("rs"), ids=lambda p: f"{p.parent.parent.name if p.parent.name == 'bugs' else p.parent.name}/{p.name}")
def test_rust_source_compiles(path, tmp_path):
    subprocess.run(["rustc", "--edition", "2021", "--crate-type", "lib", "-A", "dead_code",
                    "--out-dir", str(tmp_path), str(path)], check=True, capture_output=True)

"""The C mutants of the relational-mutation-testing baseline, for the projects with an interface.

`datasets/CRUST_bench_mutants/<project>/mutants.json` (made by make_data.py from the baseline's
`results/add100/<project>/mutants.json` and `mutants/<id>/patch.diff`) holds every valid mutant with
its metadata (`function`, `reachable_via`, `fault_class`, `semantic_change`, `observable_effect`) and
its edit, a unified diff against the project's CBench tree (`datasets/CRUST_bench/<project>/cbench/tree.json`).
`cbuild.Project.run(test_c, patch=...)` takes the edit as {relpath: new contents}; `patch_contents`
produces that with `patch(1)` in a scratch directory.
"""
from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .cbuild import MUTANTS, tree


@dataclass
class Mutant:
    project: str            # our dataset name (datasets/CRUST_bench/<project>)
    baseline: str           # the baseline's directory name
    id: str
    function: str           # the function the edit is in
    reachable_via: str      # the interface function the baseline reaches it through
    fault_class: str
    semantic_change: str
    observable_effect: str
    diff: str               # unified diff against the CBench project

    @property
    def files(self) -> list:
        return sorted(set(re.findall(r"^\+\+\+ b/(\S+)", self.diff, re.M)))


def _data(project: str) -> dict | None:
    p = MUTANTS / project / "mutants.json"
    return json.loads(p.read_text()) if p.exists() else None


def baseline_name(project: str) -> str | None:
    """The baseline's directory name for one of our projects (None: the baseline has no mutants)."""
    d = _data(project)
    return d["baseline"] if d else None


def load(project: str) -> list:
    """Every valid baseline mutant of a project ([] if the baseline has none), in the baseline's order."""
    d = _data(project)
    if d is None:
        return []
    return [Mutant(project, d["baseline"], m["id"], m["function"], m["reachable_via"], m["fault_class"],
                   m["semantic_change"], m["observable_effect"], m["diff"]) for m in d["mutants"]]


def applicable(mutants: list, functions: set) -> list:
    """The mutants an interface function reaches: the edited function or the one the baseline
    reaches it through is a function of the interface."""
    return [m for m in mutants if m.function in functions or
            any(f.strip() in functions for f in re.split(r"[,\s]+", m.reachable_via) if f.strip())]


def sample(mutants: list, k: int, seed: int = 0) -> list:
    """k mutants, spread over fault classes (round-robin over classes in a seeded order)."""
    rng = random.Random(seed)
    by = defaultdict(list)
    for m in mutants:
        by[m.fault_class].append(m)
    for v in by.values():
        rng.shuffle(v)
    classes = sorted(by)
    rng.shuffle(classes)
    out = []
    while len(out) < k and any(by.values()):
        for c in classes:
            if by[c] and len(out) < k:
                out.append(by[c].pop())
    return out


def patch_contents(m: Mutant) -> dict:
    """{relpath: mutated contents} for `cbuild.Project.run(patch=...)`."""
    files = tree(m.project)
    with tempfile.TemporaryDirectory(prefix="cft_patch_") as d:
        d = Path(d)
        for rel in m.files:
            if rel not in files:
                raise FileNotFoundError(f"{m.project} {m.id}: {rel} not in the CBench tree of {m.project}")
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(files[rel], d / rel)
        r = subprocess.run(["patch", "-p1", "--silent", "--batch"], input=m.diff, text=True, cwd=d,
                           capture_output=True)
        if r.returncode != 0:
            raise RuntimeError(f"{m.project} {m.id}: patch failed: {(r.stdout + r.stderr)[-300:]}")
        return {rel: (d / rel).read_text(errors="replace") for rel in m.files}

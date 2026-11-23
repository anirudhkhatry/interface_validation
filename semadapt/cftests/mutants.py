"""The C mutants of the relational-mutation-testing baseline, for the projects with an interface.

The baseline (`relational_mutation_testing_baseline/results/add100/<project>/`) stores, per mutant,
its metadata in `mutants.json` (`function`, `reachable_via`, `fault_class`, `semantic_change`,
`observable_effect`, `valid`) and its edit as `mutants/<id>/patch.diff`, a unified diff against the
CBench project (`datasets/CBench/<name>`). `rmt.cbench.Project.run(test_c, patch=...)` takes the edit
as {relpath: new contents}; `patch_contents` produces that with `patch(1)` in a scratch directory.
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

BASELINE = Path("/nas/CRUST-bench-COLM/CRUST-bench/relational_mutation_testing_baseline")
RESULTS = BASELINE / "results" / "add100"
CBENCH = Path("/nas/CRUST-bench-COLM/CRUST-bench/datasets/CBench")
ALIASES = {"2DPartInt": "proj_2DPartInt", "42-Kocaeli-Printf": "proj_42_Kocaeli_Printf"}


@dataclass
class Mutant:
    project: str            # our dataset name (datasets/<project>)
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


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def baseline_name(project: str) -> str | None:
    """The baseline's directory for one of our projects (names differ in punctuation)."""
    if not RESULTS.is_dir():
        return None
    want = {_norm(project), _norm(ALIASES.get(project, project))}
    for d in sorted(RESULTS.iterdir()):
        if (d / "mutants.json").exists() and _norm(d.name) in want:
            return d.name
    return None


def load(project: str) -> list:
    """Every valid baseline mutant of a project ([] if the baseline has none)."""
    name = baseline_name(project)
    if name is None:
        return []
    meta = json.loads((RESULTS / name / "mutants.json").read_text())
    out = []
    for m in meta.get("mutants", []):
        if str(m.get("valid")) != "True":
            continue
        diff_path = RESULTS / name / "mutants" / m["id"] / "patch.diff"
        if not diff_path.exists():
            continue
        out.append(Mutant(project, name, m["id"], m.get("function", ""), m.get("reachable_via", "") or "",
                          m.get("fault_class", ""), m.get("semantic_change", ""), m.get("observable_effect", ""),
                          diff_path.read_text(errors="replace")))
    return out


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


def patch_contents(m: Mutant, cbench_dir: Path | None = None) -> dict:
    """{relpath: mutated contents} for `rmt.cbench.Project.run(patch=...)`."""
    root = cbench_dir or CBENCH / m.baseline
    if not root.is_dir():
        from_alias = CBENCH / m.project
        root = from_alias if from_alias.is_dir() else root
    with tempfile.TemporaryDirectory(prefix="cft_patch_") as d:
        d = Path(d)
        for rel in m.files:
            src = root / rel
            if not src.exists():
                raise FileNotFoundError(f"{m.project} {m.id}: {rel} not in {root}")
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, d / rel)
        r = subprocess.run(["patch", "-p1", "--silent", "--batch"], input=m.diff, text=True, cwd=d,
                           capture_output=True)
        if r.returncode != 0:
            raise RuntimeError(f"{m.project} {m.id}: patch failed: {(r.stdout + r.stderr)[-300:]}")
        return {rel: (d / rel).read_text(errors="replace") for rel in m.files}

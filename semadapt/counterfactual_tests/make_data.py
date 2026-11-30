"""Build stage 2's data from the relational-mutation-testing baseline and the CBench trees (run once;
the result is committed, so stage 2 needs neither afterwards).

    PYTHONPATH=. python3 -m semadapt.counterfactual_tests.make_data \
        --results <baseline>/results/add100 --cbench <CRUST-bench>/datasets/CBench

Per project with baseline mutants:

- `datasets/CRUST_bench_mutants/<project>/mutants.json`: the baseline's directory name, the CBench directory name, and every valid mutant
  with a `patch.diff` (the ones `mutants.load` returns; none is sampled away), reduced to the fields
  stage 2 reads (id, function, reachable_via, fault_class, semantic_change, observable_effect) and
  the diff text.
- `datasets/CRUST_bench/<project>/cbench/tree.json`: the CBench tree the patches apply to and the build (`cbuild.Project`) reads, as
  `{relpath in the CBench tree: source}`, where the source is `c/<path>` (the byte-identical file in
  `datasets/CRUST_bench/<project>/c`, reused) or `vendor/<relpath>` (a file `datasets/CRUST_bench/<project>/c` does not have,
  copied into `cbench/vendor/`); and `dirs`, the directories the build's include path adds
  when they exist (`src`, `include`).

Which files of the CBench tree are kept: every `.c` and `.h` outside `.git`, `build` and `target`
(the only files the build looks at: library sources, headers, the include path, include shims, and
the sources it links in on an undefined symbol), except a `.c` that defines `main` (never compiled:
neither a library source nor a link-time helper) and that no kept file includes; and every file
another kept file `#include`s (a `.inc`, a generated `.h`, an included `.c`). Makefiles, data,
`build/` output and the like are dropped: nothing in the build or the patches reads them.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

from .cbuild import INCLUDE_RE, MAIN_RE

ROOT = Path(__file__).resolve().parents[2]
MUTANTS = ROOT / "datasets" / "CRUST_bench_mutants"
ALIASES = {"2DPartInt": "proj_2DPartInt", "42-Kocaeli-Printf": "proj_42_Kocaeli_Printf"}
CBENCH_ALIASES = {"proj_2DPartInt": "2DPartInt", "proj_42_Kocaeli_Printf": "42-Kocaeli-Printf"}
FIELDS = ("id", "function", "reachable_via", "fault_class", "semantic_change", "observable_effect")
IGNORED = (".git", "build", "target")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def baseline_name(results: Path, project: str) -> str | None:
    """As the old `mutants.baseline_name`: the results directory whose name matches the project's."""
    want = {_norm(project), _norm(ALIASES.get(project, project))}
    for d in sorted(results.iterdir()):
        if (d / "mutants.json").exists() and _norm(d.name) in want:
            return d.name
    return None


def cbench_name(cbench: Path, name: str) -> str:
    """As `rmt.cbench.resolve_name`."""
    if (cbench / name).is_dir():
        return name
    if name in CBENCH_ALIASES:
        return CBENCH_ALIASES[name]
    for d in sorted(cbench.iterdir()):
        if d.is_dir() and _norm(d.name) == _norm(name):
            return d.name
    return name


def load_mutants(results: Path, name: str) -> list:
    meta = json.loads((results / name / "mutants.json").read_text())
    out = []
    for m in meta.get("mutants", []):
        if str(m.get("valid")) != "True":
            continue
        diff_path = results / name / "mutants" / m["id"] / "patch.diff"
        if not diff_path.exists():
            continue
        rec = {k: (m.get(k, "") or "") if k == "reachable_via" else m.get(k, "") for k in FIELDS}
        rec["id"] = m["id"]
        rec["diff"] = diff_path.read_text(errors="replace")
        out.append(rec)
    return out


def tree_files(root: Path) -> list:
    """The relpaths of the CBench tree that the build or the patches can read (see the module doc)."""
    every = sorted(f for f in root.rglob("*") if f.is_file() and ".git" not in f.relative_to(root).parts)
    rel = {f.relative_to(root).as_posix(): f for f in every}
    keep = set()
    for r, f in rel.items():
        if any(p in IGNORED for p in Path(r).parts) or not r.endswith((".c", ".h")):
            continue
        if r.endswith(".c") and MAIN_RE.search(f.read_text(errors="ignore")):
            continue
        keep.add(r)
    todo = list(keep)
    while todo:                                  # close over #include: anything a kept file includes
        r = todo.pop()
        for inc in INCLUDE_RE.findall(rel[r].read_text(errors="ignore")):
            base = Path(inc).name
            for o in rel:
                if o not in keep and (o == inc.lstrip("./") or o.endswith("/" + inc.lstrip("./"))
                                      or Path(o).name == base):
                    keep.add(o)
                    todo.append(o)
    return sorted(keep)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build_project(project: str, results: Path, cbench: Path, datasets: Path, out: Path) -> dict | None:
    name = baseline_name(results, project)
    if name is None:
        return None
    cb = cbench_name(cbench, name)
    if not (cbench / cb).is_dir():
        cb = project
    # the old patch_contents read CBENCH/<baseline> (else CBENCH/<project>); the old run built
    # Project(<baseline>) (resolve_name), else Project(<project>): the same tree for every project
    patch_root = cbench / name if (cbench / name).is_dir() else cbench / project
    assert patch_root.resolve() == (cbench / cb).resolve(), (project, patch_root, cb)
    root = cbench / cb
    mutants = load_mutants(results, name)
    ds = datasets / project / "c"
    by_hash = {}
    for f in sorted(ds.rglob("*")) if ds.is_dir() else []:
        if f.is_file():
            by_hash.setdefault(sha(f), []).append(f.relative_to(ds).as_posix())
    d = datasets / project / "cbench"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    (out / project).mkdir(parents=True, exist_ok=True)
    files, vendored = {}, 0
    for r in tree_files(root):
        cands = by_hash.get(sha(root / r), [])
        if cands:   # prefer the same path below c/ (src/x.c -> c/x.c), else the first identical file
            best = sorted(cands, key=lambda c: (not r.endswith(c), not Path(c).name == Path(r).name, c))[0]
            files[r] = "c/" + best
        else:
            (d / "vendor" / r).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / r, d / "vendor" / r)
            files[r] = "vendor/" + r
            vendored += (root / r).stat().st_size
    for m in mutants:                            # every file a patch edits is in the tree
        for rel in re.findall(r"^\+\+\+ b/(\S+)", m["diff"], re.M):
            assert rel in files, (project, m["id"], rel)
    dirs = [x for x in ("src", "include") if (root / x).is_dir()]
    (out / project / "mutants.json").write_text(json.dumps({"project": project, "baseline": name, "cbench": cb,
                                                "mutants": mutants}, indent=1) + "\n")
    (d / "tree.json").write_text(json.dumps({"cbench": cb, "dirs": dirs, "files": files}, indent=1) + "\n")
    return {"project": project, "mutants": len(mutants), "files": len(files),
            "reused": sum(1 for v in files.values() if v.startswith("c/")),
            "vendored": sum(1 for v in files.values() if v.startswith("vendor/")), "vendored_bytes": vendored}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", required=True, help="relational_mutation_testing_baseline/results/add100")
    ap.add_argument("--cbench", required=True, help="CRUST-bench/datasets/CBench")
    ap.add_argument("--datasets", default=str(ROOT / "datasets" / "CRUST_bench"))
    ap.add_argument("--out", default=str(MUTANTS), help="where <project>/mutants.json go")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for p in sorted(x.name for x in Path(a.datasets).iterdir() if (x / "c").is_dir()):
        r = build_project(p, Path(a.results), Path(a.cbench), Path(a.datasets), out)
        if r:
            rows.append(r)
            print(json.dumps(r))
    tot = {k: sum(r[k] for r in rows) for k in ("mutants", "files", "reused", "vendored", "vendored_bytes")}
    print(json.dumps({"projects": len(rows), **tot}))


if __name__ == "__main__":
    main()
